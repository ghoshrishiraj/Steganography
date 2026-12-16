"""LSB-2 text decryption: recover the hidden text from embed.png.

Reads the 32-bit byte-length header from the 2 LSBs of the first six
pixels, extracts exactly (length x 4) 2-bit symbols starting at the
seventh pixel, reassembles the bytes and decodes UTF-8. Text recovery is
LOSSLESS — the recovered string is byte-identical to what was embedded.

Also writes decrypt_cover.png: the embed with the used channels' LSBs
padded (all-0s/all-1s coin flips, seed 42) — unused channels still hold
the cover's exact original values.

Run from anywhere:  python testing\\LSB2_text\\decryption.py
Reads  embed.png                            (this folder)
Writes decrypt_text.txt, decrypt_cover.png  (this folder), prints the text
"""

import os

import cv2
import numpy as np

BITS = 2
HEADER_BITS = 32
HEADER_PIXELS = 6
HEADER_SLOTS = HEADER_BITS // BITS
SEED = 42
HERE = os.path.dirname(os.path.abspath(__file__))
CONTROL_CHARS = {chr(c) for c in range(32)} - {'\n', '\r', '\t'}


def decrypt(embed, rng):
    mask = (1 << BITS) - 1
    keep = 0xFF & ~mask
    flat = embed.reshape(-1)

    n_bytes = 0
    for sym in (flat[:HEADER_SLOTS] & mask):
        n_bytes = (n_bytes << 2) | int(sym)
    start = HEADER_PIXELS * 3
    n_slots = n_bytes * 4
    if n_bytes == 0 or start + n_slots > flat.size:
        raise SystemExit(f'invalid header ({n_bytes} bytes) — not an LSB2_text stego image?')

    quads = (flat[start:start + n_slots] & mask).reshape(-1, 4)
    data = ((quads[:, 0] << 6) | (quads[:, 1] << 4) |
            (quads[:, 2] << 2) | quads[:, 3]).astype(np.uint8)
    try:
        text = data.tobytes().decode('utf-8')
    except UnicodeDecodeError:
        raise SystemExit('payload is not valid UTF-8 — not an LSB2_text stego image?')
    # The header carries no magic marker, so a carrier with no payload can
    # decode to a short run of junk. Control characters are the giveaway:
    # real text payloads never contain them (newlines/tabs excepted).
    if CONTROL_CHARS & set(text):
        raise SystemExit('no hidden text found — this image carries no payload')

    cover = flat.copy()
    pad = rng.integers(0, 2, HEADER_SLOTS + n_slots, dtype=np.uint8) * mask
    cover[:HEADER_SLOTS] = (cover[:HEADER_SLOTS] & keep) | pad[:HEADER_SLOTS]
    cover[start:start + n_slots] = (cover[start:start + n_slots] & keep) | pad[HEADER_SLOTS:]
    return cover.reshape(embed.shape), text


def main():
    embed = cv2.imread(os.path.join(HERE, 'embed.png'))
    if embed is None:
        raise SystemExit('embed.png not found next to this script — run encryption.py first')

    rng = np.random.default_rng(SEED)
    cover, text = decrypt(embed, rng)
    cv2.imwrite(os.path.join(HERE, 'decrypt_cover.png'), cover)
    with open(os.path.join(HERE, 'decrypt_text.txt'), 'w', encoding='utf-8') as f:
        f.write(text)
    print(f'LSB-{BITS} text: recovered {len(text.encode("utf-8"))} bytes -> "{text}"')
    print('written to decrypt_text.txt (+ decrypt_cover.png, cover-sized)')


if __name__ == '__main__':
    main()
