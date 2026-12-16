"""LSB-2 decryption: split embed.png back into its two images.

Recovers per BGR channel:
  decrypt_cover.png   the cover's 6 kept MSBs, low 2 bits padded
  decrypt_secret.png  the secret's 2 stored MSBs, low 6 bits padded

Padding uses the original main.py scheme (one coin flip -> all-0s or all-1s),
seeded so every run reproduces the same output. Recovery of the *stored* bits
is always 100%; the padding only fills the bits that were never transmitted.

Run from anywhere:  python testing\\LSB2\\decryption.py
Reads  embed.png                             (this folder)
Writes decrypt_cover.png, decrypt_secret.png (this folder)
"""

import os

import cv2
import numpy as np

BITS = 4
SEED = 42
HERE = os.path.dirname(os.path.abspath(__file__))


def decrypt(embed, rng):
    keep = 0xFF & ~((1 << BITS) - 1)

    def pad(bits):
        # original main.py padding: a repeated coin flip -> all-0s or all-1s
        return rng.integers(0, 2, embed.shape, dtype=np.uint8) * ((1 << bits) - 1)

    cover = (embed & keep) | pad(BITS)
    secret = ((embed & ((1 << BITS) - 1)) << (8 - BITS)) | pad(8 - BITS)
    return cover, secret


def main():
    embed = cv2.imread(os.path.join(HERE, 'embed.png'))
    if embed is None:
        raise SystemExit('embed.png not found next to this script — run encryption.py first')

    cover, secret = decrypt(embed, np.random.default_rng(SEED))
    cv2.imwrite(os.path.join(HERE, 'decrypt_cover.png'), cover)
    cv2.imwrite(os.path.join(HERE, 'decrypt_secret.png'), secret)
    print(f'LSB-{BITS}: embed.png -> decrypt_cover.png + decrypt_secret.png (seed {SEED})')


if __name__ == '__main__':
    main()
