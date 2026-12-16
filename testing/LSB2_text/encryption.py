"""LSB-2 text encryption: hide a UTF-8 text string inside cover.png at the
cover's NATIVE size -> embed.png. Same pixel-aligned layout as ../LSB2_image,
with a byte-length header instead of width/height.

Layout: a 32-bit big-endian byte-length header in the 2 LSBs of the first
six pixels (36 slots, 4 unused); the text bytes (MSB-first, four 2-bit
symbols per byte) start at the seventh pixel. Untouched channels keep the
cover's exact values. Unlike image payloads, text recovery is LOSSLESS —
all 8 bits of every byte are stored, so the text comes back exactly.

Fit condition:  (text_bytes * 8) + 36  <=  cover_w * cover_h * 3 * 2
             -> 196,603 bytes max for a 512x512 BGR cover.

This hides the text (steganography); it does not encrypt it — anyone who
knows the layout can read it back.

Run from anywhere:  python testing\\LSB2_text\\encryption.py ["your text"]
Reads  cover.png     (this folder)
Writes embed.png     (this folder, cover-sized — must stay PNG)
"""

import os
import sys

import cv2
import numpy as np

BITS = 2
HEADER_BITS = 32
HEADER_PIXELS = 6                       # pixel-aligned: payload starts at pixel 7
HEADER_SLOTS = HEADER_BITS // BITS      # 16 channel slots carry the header
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TEXT = 'Good Afternoon'


def encrypt(cover, text):
    data = np.frombuffer(text.encode('utf-8'), dtype=np.uint8)
    ch, cw = cover.shape[:2]
    need = data.size * 8 + HEADER_PIXELS * 3 * BITS
    have = cw * ch * 3 * BITS
    if data.size == 0:
        raise SystemExit('empty text — nothing to embed')
    if need > have:
        cap = (have - HEADER_PIXELS * 3 * BITS) // 8
        raise SystemExit(f'text too long: {data.size} bytes > capacity {cap} bytes '
                         f'for this cover — use a larger cover')

    keep = 0xFF & ~((1 << BITS) - 1)                    # 0xFC
    flat = cover.reshape(-1).copy()

    symbols = np.array([(data.size >> s) & 0b11 for s in range(30, -2, -2)],
                       dtype=np.uint8)
    flat[:HEADER_SLOTS] = (flat[:HEADER_SLOTS] & keep) | symbols

    start = HEADER_PIXELS * 3                           # channel 18
    payload = np.stack([(data >> 6) & 3, (data >> 4) & 3,
                        (data >> 2) & 3, data & 3], axis=1).reshape(-1)
    flat[start:start + payload.size] = (flat[start:start + payload.size] & keep) | payload
    return flat.reshape(cover.shape)


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TEXT
    cover = cv2.imread(os.path.join(HERE, 'cover.png'))
    if cover is None:
        raise SystemExit('cover.png not found next to this script')

    embed = encrypt(cover, text)
    cv2.imwrite(os.path.join(HERE, 'embed.png'), embed)
    n = len(text.encode('utf-8'))
    used = HEADER_SLOTS + n * 4
    print(f'LSB-{BITS} text: embedded {n} bytes ("{text}") into cover.png -> '
          f'embed.png ({embed.shape[1]}x{embed.shape[0]}, cover-sized)')
    print(f'channels touched: {used} of {embed.size} ({100 * used / embed.size:.4f}%)')
    print('note: embed.png must stay PNG — saving it as JPEG destroys the payload')


if __name__ == '__main__':
    main()
