"""Production LSB-2 decryption: recover both images from embed.png.

Reads the 32-bit width/height header from the 2 LSBs of the first six
pixels, extracts exactly (w*h*3) 2-bit payload symbols starting at the
seventh pixel, and reshapes the secret to its true original dimensions.
The recovered cover keeps the embed's (= original cover's) dimensions;
only the channels used for header+payload get padded LSBs — unused
channels still hold the cover's exact original values.

Missing bits are padded with the original main.py scheme (all-0s/all-1s
coin flips), seeded (42) so every run reproduces identical output. The
cover pad is drawn before the secret pad — keep that order.

Two layouts are read. If the 64-bit v2 magic is present at channels 16..47
the improved channel of `scatter.py` is used (whitening / placement / OPAP,
46-pixel header, CRC and keyed tag); otherwise the file is decoded as the
original raster-order embed above. Detection is automatic, so existing
embeds keep working and callers need no new arguments.

A v2 payload is verified before it is returned: the CRC32 covers the symbols
as stored, so corruption fails it whatever the key, and the tag covers the
symbols as recovered, so only a wrong key fails that. The two are reported
apart. The original layout has neither and cannot gain them retroactively.

Run from anywhere:  python testing\\LSB2_image\\decryption.py
Reads  embed.png                           (this folder)
Writes decrypt_cover.png, decrypt_secret.png (this folder)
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
HEADER_PIXELS = 6
HEADER_SLOTS = HEADER_BITS // BITS
SEED = 42


def decrypt(embed, rng, bits=BITS, *, password=None):
    """k-bit extract (bits = 2 or 4) — must match the depth used at embed.
    The 32-bit header is always read from the 2 LSBs of the first 16
    channels, whatever the payload depth.

    A v3 (whitened / scattered / OPAP) embed is detected from its 64-bit
    header magic and decoded accordingly; it carries its own payload depth,
    so a `bits` mismatch is reported instead of silently returning noise,
    and its CRC — plus its tag, when one was set — is checked before
    anything is returned. `password` is required only for an embed that had
    one at embed time."""
    if bits not in (2, 4):
        raise SystemExit('bits must be 2 or 4')
    flat = embed.reshape(-1)

    layout = sc.detect(flat)
    if layout == 'v3':
        return _decrypt_v3(embed, flat, rng, bits, password)
    if layout == 'prototype':
        raise sc.FormatError('this image was made by an unreleased prototype '
                             'of this format — re-embed the secret')
    if password:
        raise SystemExit('this image has no password — it uses the original '
                         'raster layout, which cannot carry one')

    mask = (1 << bits) - 1
    keep = 0xFF & ~mask

    header = 0
    for sym in (flat[:HEADER_SLOTS] & 0b11):            # header: 2-bit always
        header = (header << 2) | int(sym)
    sw, sh = header >> 16, header & 0xFFFF
    start = HEADER_PIXELS * 3
    n = sw * sh * 3
    if sw == 0 or sh == 0 or start + n > flat.size:
        raise SystemExit(f'invalid header ({sw}x{sh}) — not an LSB2_image stego image?')

    cover = flat.copy()
    coins = rng.integers(0, 2, HEADER_SLOTS + n, dtype=np.uint8)
    cover[:HEADER_SLOTS] = (cover[:HEADER_SLOTS] & 0xFC) | coins[:HEADER_SLOTS] * 0b11
    cover[start:start + n] = (cover[start:start + n] & keep) | coins[HEADER_SLOTS:] * mask
    cover = cover.reshape(embed.shape)

    secret = ((flat[start:start + n] & mask) << (8 - bits)) | _pad(rng, n, 8 - bits)
    secret = secret.reshape(sh, sw, 3)
    return cover, secret


def _pad(rng, count, b):
    """Fill bits that were never stored, the original main.py way."""
    return rng.integers(0, 2, count, dtype=np.uint8) * ((1 << b) - 1)


def _decrypt_v3(embed, flat, rng, bits, password):
    """Improved channel: read the v3 header, gather the payload from wherever
    the placement put it, undo the quality layer, then the crypto layer if
    there is one. Nothing is returned until the CRC agrees, and — when a
    password was set — the tag as well."""
    sw, sh, depth, feats, salt, want_crc, want_tag = sc.read_header(flat)
    if depth != bits:
        raise SystemExit(f'this embed stores {depth}-bit symbols but extraction '
                         f'was asked for {bits} — use bits={depth}')
    keyed = bool(feats & sc.FLAG_KEYED)
    if keyed and not password:
        raise SystemExit('this image is password-protected — supply the password')
    if password and not keyed:
        raise SystemExit('this image has no password — leave the password empty')

    mask = (1 << bits) - 1
    keep = 0xFF & ~mask
    n = sw * sh * 3
    if sw == 0 or sh == 0 or sc.HEADER_CH + n > flat.size:
        raise SystemExit(f'invalid header ({sw}x{sh}) — not an LSB2_image stego image?')

    place = sc.Placement(flat.size, salt, bool(feats & sc.FLAG_SCATTER))
    stream = sc.whitening(salt) if feats & sc.FLAG_WHITEN else None
    dk = sc.derive_key(password, salt) if keyed else None
    enc = sc.cipher(salt, dk) if keyed else None
    tag = sc.new_tag(salt, dk, sw, sh, bits) if keyed else None
    crc = 0

    cover = flat.copy()
    cover[:sc.HEADER_CH] = ((cover[:sc.HEADER_CH] & 0xFC)
                            | _pad(rng, sc.HEADER_CH, 2))
    secret = np.empty(n, np.uint8)

    for start in range(0, n, sc.CHUNK):                 # bounded memory per pass
        count = min(sc.CHUNK, n - start)
        pos = place.slice(start, count)
        stored = flat[pos] & mask
        crc = zlib.crc32(stored.tobytes(), crc)
        payload = (stored ^ (stream.slice(start, count) & mask)) if stream else stored
        if keyed:
            payload = payload ^ (enc.slice(start, count) & mask)
            tag.update(payload.tobytes())
        secret[start:start + count] = (payload << (8 - bits)) | _pad(rng, count, 8 - bits)
        cover[pos] = (cover[pos] & keep) | _pad(rng, count, bits)

    if crc != want_crc:
        raise sc.IntegrityError(
            'this image was damaged after embedding — the payload failed its '
            'checksum, so no secret can be recovered from it')
    if keyed and tag.digest(sc.TAG_BYTES) != want_tag:
        raise sc.IntegrityError(
            'wrong password — the payload is intact but did not unlock')

    return cover.reshape(embed.shape), secret.reshape(sh, sw, 3)


def main():
    """[bits] [--password=...] — the password is needed only for an embed
    that was given one."""
    argv = sys.argv[1:]
    password = next((a.split('=', 1)[1] for a in argv
                     if a.startswith('--password=')), None)
    pos = [a for a in argv if not a.startswith('--')]
    bits = int(pos[0]) if pos else BITS
    embed = cv2.imread(os.path.join(HERE, 'embed.png'))
    if embed is None:
        raise SystemExit('embed.png not found next to this script — run encryption.py first')

    rng = np.random.default_rng(SEED)
    cover, secret = decrypt(embed, rng, bits, password=password)
    cv2.imwrite(os.path.join(HERE, 'decrypt_cover.png'), cover)
    cv2.imwrite(os.path.join(HERE, 'decrypt_secret.png'), secret)
    print(f'LSB-{bits} prod: embed.png -> decrypt_cover.png '
          f'({cover.shape[1]}x{cover.shape[0]}, cover-sized) + decrypt_secret.png '
          f'({secret.shape[1]}x{secret.shape[0]}, true secret size)')


if __name__ == '__main__':
    main()
