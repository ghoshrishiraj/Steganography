"""Improved 4-bit image-in-image channel (v3): whitening, placement, OPAP.

Two layers, and keeping them apart is the whole design
------------------------------------------------------
Plain 4-bit substitution writes the secret's four MSBs into the cover's four
LSBs in raster order. The residual is `secret_nibble - cover_low_nibble`, so
it carries two visible structures: the secret's own arrangement (a readable
ghost, ending on a hard boundary) and the cover's iso-level contours (rings
and waves on any gradient).

  THE QUALITY LAYER fixes that, and it is always on for 4-bit embeds. It is
  driven entirely by the SALT, which is written in the clear in the header,
  so it needs no password and behaves identically whether or not one is set:

    whitening   payload symbols are XORed with a SHAKE-256 keystream derived
                from the salt. What lands in the cover is uniform and
                independent of the secret -- not just rearranged, so the
                secret's histogram stops leaking too.

                This is NOT encryption. The salt is in the header, so anyone
                can regenerate this keystream and undo it. It is a visual
                measure only; call it whitening, never encryption.

    placement   symbol i goes to a salt-derived cover channel, so a small
                secret is spread over the whole image instead of filling a
                block at the top. A 4-round Feistel network with cycle
                walking -- a stateless bijection, so position i is derived
                arithmetically and no permutation array is ever built. Peak
                memory is one CHUNK of indices, whatever the cover size.

    OPAP        after substitution, add or subtract 2**k where that lands
                closer to the original. 2**k does not touch the low k bits,
                so the payload is untouched and |stego - cover| drops from
                <=2**k - 1 to <=2**(k-1) -- EXCEPT at the ends of the range,
                where the adjustment would clip (see `opap`).

    CRC32       over the symbols as stored. Catches accidental damage, and
                catches it whatever the password situation, because it is
                computed after the quality layer. It is a checksum, not a
                MAC: it detects accidents, not an adversary.

  THE CRYPTO LAYER is optional and sits UNDERNEATH the quality layer: the
  payload is enciphered first, and the quality layer then treats the result
  as its input. Because the quality layer's inputs -- salt, placement,
  keystream -- do not depend on the password, turning encryption on changes
  which bits get written but not how they are written, so the visual result
  is statistically identical either way (the tests measure this).

    cipher      password -> scrypt(n=2**14, r=8, p=1) -> 32-byte key, then a
                second, independent SHAKE-256 keystream XORed over the
                payload. Same KDF parameters as the .docx and PDF channels.

    tag         a 64-bit keyed SHAKE tag over the payload as recovered,
                written only when a password is set. A wrong password fails
                the tag while the CRC still passes, so "wrong password" and
                "image damaged" are reported apart instead of returning noise.

Header (v3) -- 138 channels = 46 whole pixels, 2 bits per channel:

    channels     bits  field
    0   .. 15      32  secret width (16) | secret height (16)  <- as legacy
    16  .. 47      64  MAGIC
    48  .. 51       8  VERSION
    52  .. 55       8  FLAGS = depth (high nibble) | feature bits
    56  .. 87      64  SALT -- drives the quality layer; deliberately public
    88  .. 103     32  CRC32 of the payload as stored
    104 .. 135     64  TAG over the payload as recovered, 0 when no password
    136 .. 137      4  reserved, written as 0

Width/height sit exactly where the legacy header puts them, so dimension
parsing is shared. The 64-bit MAGIC at channels 16..47 is what tells the two
formats apart: in a legacy file those channels are ordinary payload, so the
chance of a false match is 2**-64.

Honest limits. A password hides the payload's content; it does not hide that
a payload exists. The channel count, the size, the salt and the header are
all in the clear, and LSB replacement keeps its usual statistical signature
wherever the symbols land. Without a password there is no confidentiality at
all -- only better-looking output and a checksum.
"""

import hashlib
import zlib

import numpy as np

MAGIC = 0x5354474F494D4732          # b'STGOIMG2', 64 bits, channels 16..47
VERSION = 3
OLD_VERSIONS = (1, 2)               # unreleased prototypes, for a clear error
V1_MAGIC = 0xA55A3C                 # v1 had its own shorter magic
V1_MAGIC_SPAN = (18, 30)

SCRYPT_N, SCRYPT_R, SCRYPT_P, DK_LEN = 1 << 14, 8, 1, 32

FLAG_SCATTER = 0x01                 # positions come from the Feistel permutation
FLAG_OPAP = 0x02                    # OPAP was applied (informational: extraction
                                    # does not need it -- OPAP preserves the bits)
FLAG_KEYED = 0x04                   # SALT is a salt; keystream/permutation need the key
FLAG_WHITEN = 0x08                  # payload was XORed with the keystream

# v2 header map: (first channel, stop channel), 2 bits carried per channel.
H_DIMS = (0, 16)                    # 32 bits
H_MAGIC = (16, 48)                  # 64
H_VERSION = (48, 52)                # 8
H_FLAGS = (52, 56)                  # 8
H_SALT = (56, 88)                   # 64
H_CRC = (88, 104)                   # 32
H_TAG = (104, 136)                  # 64
H_RSVD = (136, 138)                 # 4
HEADER_CH = 138                     # payload starts at channel 138 = pixel 46
HEADER_PIXELS = HEADER_CH // 3

CHUNK = 1 << 16                     # symbols processed per pass: bounds memory.
                                    # The Feistel works in uint64, so a chunk
                                    # costs ~8 bytes per symbol several times
                                    # over in temporaries; 64 Ki keeps that
                                    # near 3 MB whatever the cover size.
KEYSTREAM_BLOCK = 1 << 16           # bytes of keystream per SHAKE call
ROUNDS = 4                          # Feistel rounds
TAG_BYTES = 8


class FormatError(SystemExit):
    """Raised for a header this build cannot decode."""


class IntegrityError(SystemExit):
    """Raised when the payload does not match what the header recorded."""


# --------------------------------------------------------------------------
# Header
# --------------------------------------------------------------------------

def _put(flat, span, value):
    """Store `value` as 2-bit symbols, MSB first, across a channel span."""
    lo, hi = span
    nbits = (hi - lo) * 2
    if value >> nbits:
        raise ValueError(f'{value} does not fit in {nbits} bits')
    syms = np.array([(value >> s) & 0b11 for s in range(nbits - 2, -2, -2)],
                    dtype=np.uint8)
    flat[lo:hi] = (flat[lo:hi] & 0xFC) | syms


def _get(flat, span):
    lo, hi = span
    value = 0
    for sym in flat[lo:hi] & 0b11:
        value = (value << 2) | int(sym)
    return value


def write_header(flat, sw, sh, bits, feats, salt, crc, tag):
    """Write the whole v2 header into the first HEADER_CH channels in place."""
    _put(flat, H_DIMS, (sw << 16) | sh)
    _put(flat, H_MAGIC, MAGIC)
    _put(flat, H_VERSION, VERSION)
    _put(flat, H_FLAGS, (bits << 4) | feats)
    _put(flat, H_SALT, salt)
    _put(flat, H_CRC, crc)
    _put(flat, H_TAG, int.from_bytes(tag, 'big'))
    _put(flat, H_RSVD, 0)


def detect(flat):
    """'v3', 'prototype' or 'legacy' — which layout this image carries."""
    if flat.size >= HEADER_CH and _get(flat, H_MAGIC) == MAGIC:
        return 'v3' if _get(flat, H_VERSION) == VERSION else 'prototype'
    if flat.size >= 30 and _get(flat, V1_MAGIC_SPAN) == V1_MAGIC:
        return 'prototype'
    return 'legacy'


def read_header(flat):
    """Parse a v3 header -> (sw, sh, bits, feats, salt, crc, tag)."""
    version = _get(flat, H_VERSION)
    if version != VERSION:
        raise FormatError(f'this image was made by an unreleased prototype '
                          f'(format version {version}, this build writes '
                          f'{VERSION}) — re-embed the secret')
    flags = _get(flat, H_FLAGS)
    bits = flags >> 4
    if bits not in (2, 4):
        raise FormatError(f'stego header declares a {bits}-bit payload depth, '
                          f'which is not 2 or 4 — header corrupted?')
    dims = _get(flat, H_DIMS)
    return (dims >> 16, dims & 0xFFFF, bits, flags & 0x0F, _get(flat, H_SALT),
            _get(flat, H_CRC), _get(flat, H_TAG).to_bytes(TAG_BYTES, 'big'))


# --------------------------------------------------------------------------
# Key material
# --------------------------------------------------------------------------

def material(domain, salt, dk=b''):
    """Domain-separated input for one derived stream, so the quality
    keystream, the placement, the cipher and the tag never share output.

    Quality-layer callers pass no `dk`: those streams depend on the salt
    alone, which is what makes the visual result independent of whether a
    password was set."""
    return domain + salt.to_bytes(8, 'big') + dk


def derive_key(password, salt):
    """password -> 32-byte key. scrypt with the same parameters the .docx and
    PDF channels use, so a weak password costs an attacker real work per
    guess rather than one hash."""
    if isinstance(password, str):
        password = password.encode('utf-8')
    return hashlib.scrypt(password, salt=b'STGO-img-v3' + salt.to_bytes(8, 'big'),
                          n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=DK_LEN)


# --------------------------------------------------------------------------
# Whitening — bounded memory, seekable
# --------------------------------------------------------------------------

class Keystream:
    """SHAKE-256 keystream in fixed blocks. `slice(start, count)` returns the
    bytes for symbols [start, start+count) without generating the rest, so
    memory depends on the chunk size and never on the payload size.

    Build it with `whitening(salt)` for the quality layer, or with
    `cipher(salt, dk)` for the optional crypto layer."""

    def __init__(self, material_bytes):
        self._material = material_bytes

    def _block(self, index):
        return np.frombuffer(
            hashlib.shake_256(self._material + index.to_bytes(8, 'big'))
            .digest(KEYSTREAM_BLOCK), np.uint8)

    def slice(self, start, count):
        out = np.empty(count, np.uint8)
        done, blk, off = 0, start // KEYSTREAM_BLOCK, start % KEYSTREAM_BLOCK
        while done < count:
            buf = self._block(blk)
            take = min(KEYSTREAM_BLOCK - off, count - done)
            out[done:done + take] = buf[off:off + take]
            done += take
            off = 0
            blk += 1
        return out


def whitening(salt):
    """The quality layer's keystream: salt only, so it is the same stream
    with or without a password — and reproducible by anyone, which is why it
    is whitening and not encryption."""
    return Keystream(material(b'STGO-quality-v3', salt))


def cipher(salt, dk):
    """The crypto layer's keystream: independent of the whitening stream and
    reachable only through the password."""
    return Keystream(material(b'STGO-cipher-v3', salt, dk))


# --------------------------------------------------------------------------
# Placement — a stateless keyed bijection, no permutation array
# --------------------------------------------------------------------------

_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)


def _mix(x):
    """splitmix64 finalizer — the Feistel round function. Keyed and fast, but
    a mixing function, not a cipher: the confidentiality lives in the
    keystream, this only decides where symbols land."""
    x = x ^ (x >> np.uint64(30))
    x = x * _M1
    x = x ^ (x >> np.uint64(27))
    x = x * _M2
    return x ^ (x >> np.uint64(31))


def _half_bits(m):
    b = 1
    while (1 << (2 * b)) < m:
        b += 1
    return b


class Placement:
    """Which cover channel carries payload symbol i.

    With `scatter` the map is a 4-round Feistel network over the smallest
    2b-bit domain covering the available channels, with cycle walking back
    into range. A Feistel network is a bijection for any round function, and
    cycle walking keeps it one on the shorter range, so distinct symbols can
    never collide. Nothing is stored: `slice` derives its indices from their
    ordinals, so peak memory is the chunk, not the cover.

    Takes no key — see the module docstring for why that is deliberate.
    """

    def __init__(self, total_ch, salt, scatter=True):
        self.avail = total_ch - HEADER_CH
        self.scatter = scatter
        if not scatter:
            return
        self.b = _half_bits(self.avail)
        digest = hashlib.shake_256(material(b'STGO-place-v3', salt)
                                   ).digest(8 * ROUNDS)
        self.keys = [np.uint64(int.from_bytes(digest[i * 8:(i + 1) * 8], 'big'))
                     for i in range(ROUNDS)]

    def _feistel(self, x):
        mask, bb = np.uint64((1 << self.b) - 1), np.uint64(self.b)
        left, right = x >> bb, x & mask
        for k in self.keys:
            left, right = right, left ^ (_mix(right ^ k) & mask)
        return (left << bb) | right

    def slice(self, start, count):
        if not self.scatter:
            return np.arange(start, start + count, dtype=np.int64) + HEADER_CH
        out = self._feistel(np.arange(start, start + count, dtype=np.uint64))
        limit = np.uint64(self.avail)
        for _ in range(64):                     # expected under 2 passes
            bad = out >= limit
            if not bad.any():
                return out.astype(np.int64) + HEADER_CH
            out[bad] = self._feistel(out[bad])
        raise FormatError('placement failed to converge — cover size unsupported')


# --------------------------------------------------------------------------
# OPAP
# --------------------------------------------------------------------------

def opap(original, stego, bits):
    """Optimal Pixel Adjustment Process.

    Move `stego` by +-2**bits when that lands closer to `original`. The low
    `bits` end up a multiple of 2**bits away from where they started, i.e.
    unchanged, so the payload survives exactly.

    The reachable values carrying payload nibble m are {m, m+2**bits, ...}.
    When `original` lies outside that lattice's reach -- a near-black cover
    channel holding a high nibble, or near-white holding a low one -- there
    is nothing closer and the adjustment is skipped. So the bound is
    |d| <= 2**(bits-1) for original in [2**bits, 255 - 2**bits], and the
    original |d| <= 2**bits - 1 at the saturated ends. That is a limit of
    the method, not of this implementation.
    """
    step = 1 << bits
    half = step >> 1
    o = original.astype(np.int16)
    s = stego.astype(np.int16)
    d = s - o
    down = (d > half) & (s >= step)
    up = (d < -half) & (s <= 255 - step)
    return (s - down * step + up * step).astype(np.uint8)


def opap_clipped(original, stego, bits):
    """How many channels OPAP wanted to adjust but could not (saturation)."""
    step = 1 << bits
    half = step >> 1
    o = original.astype(np.int16)
    s = stego.astype(np.int16)
    d = s - o
    return int((((d > half) & (s < step)) | ((d < -half) & (s > 255 - step))).sum())


# --------------------------------------------------------------------------
# Integrity
# --------------------------------------------------------------------------

def new_tag(salt, dk, sw, sh, bits):
    """Streaming tag over the payload as RECOVERED. Written only when a
    password is set, and keyed by it, so it separates 'wrong password' from
    'image damaged' — the CRC covers the second case on its own."""
    h = hashlib.shake_256(material(b'STGO-tag-v3', salt, dk))
    h.update(bytes([bits]) + sw.to_bytes(2, 'big') + sh.to_bytes(2, 'big'))
    return h
