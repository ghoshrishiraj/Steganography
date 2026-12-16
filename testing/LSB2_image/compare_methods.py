"""Three-way metric comparison on the SAME secret (lab 500x500), same seed:

  LSB-2 (resize)   old resize method, k=2 (formerly the LSB2 folder, removed)
  LSB-4 (resize)   ../LSB4 method (= repo original main.py), k=4
  LSB2_image       this folder: cover kept native, serialized payload

Reproduces the ../metric.md numbers for the resize methods and the lab
column of ./metric.md for prod, then writes compare.md side by side.
Fairness note: each method is measured against ITS OWN cover reference —
the resize methods against the 500x500 resized cover (their embed can
never be compared to the true cover: sizes differ, which is exactly the
production bug), prod against the true 512x512 cover.

Run:  python testing\\LSB2_image\\compare_methods.py
"""

import os

import cv2
import numpy as np

from encryption import encrypt
from decryption import decrypt, SEED
from run_test import mse, psnr, ssim

HERE = os.path.dirname(os.path.abspath(__file__))


def random_pad(shape, bits, rng):
    return rng.integers(0, 2, shape, dtype=np.uint8) * ((1 << bits) - 1)


def resize_method(cover, secret, k):
    """../run_test.py pipeline: resize cover to secret size, k-bit LSB."""
    cover = cv2.resize(cover, (secret.shape[1], secret.shape[0]))
    keep = 0xFF & ~((1 << k) - 1)
    embed = (cover & keep) | (secret >> (8 - k))
    rng = np.random.default_rng(SEED)
    dec_cover = (embed & keep) | random_pad(embed.shape, k, rng)
    dec_secret = ((embed & ((1 << k) - 1)) << (8 - k)) | random_pad(embed.shape, 8 - k, rng)
    return cover, embed, dec_cover, dec_secret        # cover = the resized reference


def prod_method(cover, secret):
    embed = encrypt(cover, secret)
    rng = np.random.default_rng(SEED)
    dec_cover, dec_secret = decrypt(embed, rng)
    return cover, embed, dec_cover, dec_secret        # cover = the true native reference


def measure(ref_cover, secret, embed, dec_cover, dec_secret):
    pairs = {
        'Invisibility — cover vs embed': (ref_cover, embed),
        'Secret recovery — secret vs decrypt_secret': (secret, dec_secret),
        'Cover recovery — cover vs decrypt_cover': (ref_cover, dec_cover),
    }
    return {title: (mse(a, b), psnr(a, b), ssim(a, b))
            for title, (a, b) in pairs.items()}


def main():
    cover = cv2.imread(os.path.join(HERE, 'cover.png'))
    secret = cv2.imread(os.path.join(HERE, 'secret.png'))

    runs = {
        'LSB-2 (resize)': resize_method(cover, secret, 2),
        'LSB-4 (resize)': resize_method(cover, secret, 4),
        'LSB2_image (native)': prod_method(cover, secret),
    }
    methods = {name: measure(ref, secret, embed, dc, ds)
               for name, (ref, embed, dc, ds) in runs.items()}

    titles = list(next(iter(methods.values())).keys())
    metric_names = ['MSE (lower = better)', 'PSNR dB (higher = better)',
                    'SSIM (higher = better)']

    lines = [
        '# LSB-2 vs LSB-4 vs LSB2_image — same secret (lab 500×500), seed 42',
        '',
        'Resize methods (the `../run_test.py` pipeline, k=2 and k=4) are measured',
        'against the 500×500 resized cover — their embed has no other valid reference, which is',
        'the production bug. LSB2_image is measured against the TRUE 512×512 cover.',
        'Secret-recovery rows are directly comparable across all three columns.',
        'Reproduce:  `python testing\\LSB2_image\\compare_methods.py`',
        '',
        '| comparison | metric | LSB-2 (resize) | LSB-4 (resize) | LSB2_image (native) | winner |',
        '|---|---|---|---|---|---|',
    ]
    higher_better = [False, True, True]                # MSE, PSNR, SSIM
    for title in titles:
        for idx, mname in enumerate(metric_names):
            vals = [methods[m][title][idx] for m in methods]
            best = max(vals) if higher_better[idx] else min(vals)
            names = [m for m, v in zip(methods, vals) if v == best]
            winner = 'tie' if len(names) > 1 else names[0]
            cells = ' | '.join(f'{v:.2f}' for v in vals)
            lines.append(f'| {title if idx == 0 else ""} | {mname} | {cells} | {winner} |')
    lines += [
        '| Stego / recovered-cover dimensions |  | 500×500 (secret-shaped — leak) '
        '| 500×500 (secret-shaped — leak) | **512×512 (cover-native)** | LSB2_image (native) |',
        '',
        '## Reading the table',
        '',
        '- **Secret recovery**: LSB2_image matches LSB-2 (resize) to within rounding — the',
        '  serialization changes nothing about payload fidelity; LSB-4 is still the',
        '  recovery king (twice the stored bits).',
        '- **Invisibility / cover recovery**: LSB2_image is the best measured AND the only',
        '  method whose numbers are against the real cover — the resize methods also',
        '  deform the cover geometrically, which MSE/SSIM against their own resized',
        '  reference cannot see.',
        '- Only LSB2_image keeps the cover dimensions in the stego image; both resize',
        '  methods leak the secret\'s shape.',
    ]
    out = os.path.join(HERE, 'compare.md')
    with open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
