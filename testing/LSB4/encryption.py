"""LSB-2 encryption: hide secret.png inside cover.png -> embed.png.

Method (per BGR channel): the cover keeps its 6 most significant bits; the
secret's 2 most significant bits are stored in the cover's 2 least
significant bits. Same pipeline as LSB/main.py with BITS=2, vectorized.

Run from anywhere:  python testing\\LSB2\\encryption.py [secret_file]
Reads  cover.png, secret.png   (this folder; or pass another secret filename,
                                e.g.  python encryption.py new_secret.png)
Writes embed.png                (this folder)
"""

import os
import sys

import cv2

BITS = 4
HERE = os.path.dirname(os.path.abspath(__file__))


def encrypt(cover, secret):
    # Resize the cover to the secret's size (same as the repo's main.py)
    cover = cv2.resize(cover, (secret.shape[1], secret.shape[0]))
    keep = 0xFF & ~((1 << BITS) - 1)            # cover bits kept (0xFC)
    return (cover & keep) | (secret >> (8 - BITS))


def main():
    secret_name = sys.argv[1] if len(sys.argv) > 1 else 'secret.png'
    cover = cv2.imread(os.path.join(HERE, 'cover.png'))
    secret = cv2.imread(os.path.join(HERE, secret_name))
    if cover is None or secret is None:
        raise SystemExit(f'cover.png / {secret_name} not found next to this script')

    embed = encrypt(cover, secret)
    cv2.imwrite(os.path.join(HERE, 'embed.png'), embed)
    print(f'LSB-{BITS}: embedded {secret_name} into cover.png -> embed.png '
          f'({embed.shape[1]}x{embed.shape[0]})')
    print('note: embed.png must stay PNG — saving it as JPEG destroys the payload')


if __name__ == '__main__':
    main()
