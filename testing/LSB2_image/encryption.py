"""Production LSB-2 encryption: hide a secret image inside cover.png at the
cover's NATIVE size -> embed.png. The cover is never resized; oversized
secrets are rejected, not resized.

Layout (pixel-aligned): a 32-bit header — secret width then height, two
16-bit big-endian fields (each limited to 65,535) — is stored in the 2 LSBs
of the first six pixels (36 slots, last 4 unused). The payload (the secret's
2 MSBs per channel, raster order) begins at the seventh pixel. Cover channels
past the payload keep their original values.

Fit condition:  (secret_w * secret_h * 3 * 2) + 36  <=  cover_w * cover_h * 3 * 2

The keyword-only `scatter` / `opap` / `key` options switch to the improved
4-bit channel in `scatter.py` (keyed pseudorandom payload placement and
Optimal Pixel Adjustment). They default OFF, so the 2-bit mode and every
existing caller keep producing byte-identical output; `decryption.py` reads
both layouts automatically. See `lsb4.md` for the measured difference.

Run from anywhere:  python testing\\LSB2_image\\encryption.py [secret_file]
Reads  cover.png, secret.png   (this folder; or pass another secret filename,
                                e.g.  python encryption.py new_secret.png)
Writes embed.png                (this folder, cover-sized — must stay PNG)
"""

import os
import sys
import zlib

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:                # loaded by path from StegoUI: no package
    sys.path.insert(0, HERE)

import scatter as sc                                        # noqa: E402

BITS = 2
HEADER_BITS = 32
HEADER_PIXELS = 6                       # pixel-aligned: payload starts at pixel 7
HEADER_SLOTS = HEADER_BITS // BITS      # 16 channel slots carry the header


def improved_default(bits):
    """Whether the v3 quality layer is on by default at this depth. 4-bit is
    where the raster layout is actually ugly, and 2-bit must stay
    byte-identical to the original, so the answer is exactly bits == 4."""
    return bits == 4


def header_channels(bits):
    """Cover channels the header occupies at this depth, for capacity sums."""
    return sc.HEADER_CH if improved_default(bits) else HEADER_PIXELS * 3


def encrypt(cover, secret, bits=BITS, *, scatter=None, opap=None,
            whiten=None, password=None, seed=None):
    """k-bit embed (bits = 2 or 4). bits=2 is the default verdict layout;
    the 32-bit header is ALWAYS stored 2 bits per channel, whatever the
    payload depth, so the header format never changes. One cover channel
    carries one secret channel either way — capacity in pixels is the
    same for both depths; only the hiding/recovery trade-off moves.

    The quality layer — whiten, scatter, opap — defaults ON for bits=4 and
    OFF for bits=2, so 4-bit embeds get the v3 channel automatically and the
    2-bit layout stays byte-identical to the original. Pass them explicitly
    only to measure one in isolation.

    whiten    XOR the payload with a salt-derived SHAKE-256 keystream before
              writing, so what lands in the cover is uniform and independent
              of the secret — values and histogram both. Not encryption: the
              salt is in the header, so anyone can undo it.
    scatter   spread the payload over the whole cover instead of a block at
              the top, via a stateless salt-derived bijection.
    opap      after substitution, nudge each written channel by +-2**bits
              where that is closer to the original. Payload-preserving.
    password  optional. Enciphers the payload BENEATH the quality layer and
              adds a keyed tag. The quality layer is driven by the salt
              alone, so supplying a password does not change how the image
              looks — only which bits are written.
    seed      pin the 64-bit header salt (tests/reproducibility). Default:
              fresh os.urandom per call, so two embeds never line up.
    """
    if bits not in (2, 4):
        raise SystemExit('bits must be 2 or 4')
    default = improved_default(bits)
    scatter = default if scatter is None else scatter
    opap = default if opap is None else opap
    whiten = default if whiten is None else whiten
    improved = scatter or opap or whiten
    if password is not None and not improved:
        raise SystemExit('a password needs the v3 channel — it is unavailable '
                         'for 2-bit embeds')
    ch, cw = cover.shape[:2]
    sh, sw = secret.shape[:2]
    if sw > 0xFFFF or sh > 0xFFFF:
        raise SystemExit(f'secret {sw}x{sh} exceeds the 16-bit header limit (65,535)')

    head_ch = sc.HEADER_CH if improved else HEADER_PIXELS * 3
    if sw * sh * 3 + head_ch > cw * ch * 3:
        cap = (cw * ch * 3 - head_ch) // 3
        raise SystemExit(f'secret too big: {sw * sh} px > capacity {cap} px '
                         f'for this cover — use a larger cover, never resize')

    keep = 0xFF & ~((1 << bits) - 1)                    # 0xFC (k=2) / 0xF0 (k=4)
    mask = (1 << bits) - 1
    flat = cover.reshape(-1).copy()

    if not improved:                                    # original layout, unchanged
        payload = (secret.reshape(-1) >> (8 - bits)).astype(np.uint8)
        header = (sw << 16) | sh
        symbols = np.array([(header >> s) & 0b11 for s in range(30, -2, -2)],
                           dtype=np.uint8)
        flat[:HEADER_SLOTS] = (flat[:HEADER_SLOTS] & 0xFC) | symbols   # header: 2-bit always

        start = HEADER_PIXELS * 3                       # channel 18
        flat[start:start + payload.size] = (flat[start:start + payload.size] & keep) | payload
        return flat.reshape(cover.shape)

    salt = int.from_bytes(os.urandom(8), 'big') if seed is None else int(seed)
    keyed = password is not None
    feats = ((sc.FLAG_SCATTER if scatter else 0)
             | (sc.FLAG_OPAP if opap else 0)
             | (sc.FLAG_KEYED if keyed else 0)
             | (sc.FLAG_WHITEN if whiten else 0))

    src = secret.reshape(-1)
    n = src.size
    # Quality layer: salt only, so none of it moves when a password is added.
    place = sc.Placement(flat.size, salt, scatter)
    stream = sc.whitening(salt) if whiten else None
    # Crypto layer: sits beneath the quality layer, reachable only by password.
    dk = sc.derive_key(password, salt) if keyed else None
    enc = sc.cipher(salt, dk) if keyed else None
    tag = sc.new_tag(salt, dk, sw, sh, bits) if keyed else None
    crc = 0

    for start in range(0, n, sc.CHUNK):                 # bounded memory per pass
        count = min(sc.CHUNK, n - start)
        plain = (src[start:start + count] >> (8 - bits)).astype(np.uint8)
        payload = plain
        if keyed:
            tag.update(plain.tobytes())                 # tag covers what comes back
            payload = plain ^ (enc.slice(start, count) & mask)
        stored = (payload ^ (stream.slice(start, count) & mask)) if whiten else payload
        crc = zlib.crc32(stored.tobytes(), crc)         # CRC covers what is written
        pos = place.slice(start, count)
        original = flat[pos]
        written = (original & keep) | stored
        if opap:
            written = sc.opap(original, written, bits)
        flat[pos] = written

    sc.write_header(flat, sw, sh, bits, feats, salt, crc,
                    tag.digest(sc.TAG_BYTES) if keyed else b'\0' * sc.TAG_BYTES)
    return flat.reshape(cover.shape)


def main():
    """[secret_file] [bits] [--password=...] [--seed=N] [--raster]

    4-bit embeds get the v3 quality channel automatically; `--raster` turns
    it off to reproduce the original layout for comparison. `--password=` is
    optional and adds encryption on top, without changing how the result
    looks."""
    argv = sys.argv[1:]
    opts = [a for a in argv if a.startswith('--')]
    pos = [a for a in argv if not a.startswith('--')]
    secret_name = pos[0] if pos else 'secret.png'
    bits = int(pos[1]) if len(pos) > 1 else BITS
    password = next((o.split('=', 1)[1] for o in opts
                     if o.startswith('--password=')), None)
    seed = next((int(o.split('=', 1)[1]) for o in opts if o.startswith('--seed=')), None)
    off = True if '--raster' in opts else None

    cover = cv2.imread(os.path.join(HERE, 'cover.png'))
    secret = cv2.imread(os.path.join(HERE, secret_name))
    if cover is None or secret is None:
        raise SystemExit(f'cover.png / {secret_name} not found next to this script')

    improved = None if off is None else False
    embed = encrypt(cover, secret, bits, scatter=improved, opap=improved,
                    whiten=improved, password=password, seed=seed)
    cv2.imwrite(os.path.join(HERE, 'embed.png'), embed)
    mode = ('raster' if improved is False or bits == 2 else
            'quality' + (' + password' if password else ''))
    print(f'LSB-{bits} prod [{mode}]: embedded {secret_name} '
          f'({secret.shape[1]}x{secret.shape[0]}) '
          f'into cover.png -> embed.png ({embed.shape[1]}x{embed.shape[0]}, cover-sized)')
    print('note: embed.png must stay PNG — saving it as JPEG destroys the payload')


if __name__ == '__main__':
    main()
