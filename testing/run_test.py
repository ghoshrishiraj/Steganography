"""Test harness: run the k-bit LSB pipeline for k=2 and k=4 and save results.

For each method, writes under testing/LSB<k>/:
  cover.png           original cover image (byte-copy of artifacts/lena.png)
  secret.png          original secret image (byte-copy of artifacts/lab.png)
  embed.png           secret embedded in cover (stego image)
  decrypt_cover.png   cover recovered from embed.png
  decrypt_secret.png  secret recovered from embed.png

Then writes testing/metric.md comparing both methods with MSE, PSNR, SSIM
(windowed 11x11), max pixel difference, and stored-bit recovery.

Pipeline is identical to LSB/main.py (and, for k=4, to the repo's original
main.py): cover resized to the secret's size, secret's k MSBs stored in the
cover's k LSBs, missing bits padded with the original's random all-0s/all-1s
scheme on decrypt (seeded here so the run is reproducible). All metric math
is float64 — the repo's psnr.py/mse_val.py overflow on uint8.
"""

import os
import shutil

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(os.path.dirname(HERE), 'artifacts')
SEED = 42


def mse(a, b):
    return float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))


def psnr(a, b):
    m = mse(a, b)
    return float('inf') if m == 0 else 10 * np.log10(255.0 ** 2 / m)


def ssim(a, b):
    """Windowed SSIM (11x11 Gaussian, sigma=1.5), averaged over BGR channels."""
    C1, C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    vals = []
    for c in range(a.shape[2]):
        x, y = a[:, :, c], b[:, :, c]
        mu_x = cv2.GaussianBlur(x, (11, 11), 1.5)
        mu_y = cv2.GaussianBlur(y, (11, 11), 1.5)
        sxx = cv2.GaussianBlur(x * x, (11, 11), 1.5) - mu_x ** 2
        syy = cv2.GaussianBlur(y * y, (11, 11), 1.5) - mu_y ** 2
        sxy = cv2.GaussianBlur(x * y, (11, 11), 1.5) - mu_x * mu_y
        s = ((2 * mu_x * mu_y + C1) * (2 * sxy + C2)) / (
            (mu_x ** 2 + mu_y ** 2 + C1) * (sxx + syy + C2))
        vals.append(s.mean())
    return float(np.mean(vals))


def maxdiff(a, b):
    return int(np.abs(a.astype(np.int32) - b.astype(np.int32)).max())


def random_pad(shape, bits, rng):
    """Original main.py padding: one coin flip, repeated -> all-0s or all-1s."""
    return rng.integers(0, 2, shape, dtype=np.uint8) * ((1 << bits) - 1)


def run_method(k, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    shutil.copyfile(os.path.join(ART, 'lena.png'), os.path.join(out_dir, 'cover.png'))
    shutil.copyfile(os.path.join(ART, 'lab.png'), os.path.join(out_dir, 'secret.png'))

    cover = cv2.imread(os.path.join(ART, 'lena.png'))
    secret = cv2.imread(os.path.join(ART, 'lab.png'))
    cover = cv2.resize(cover, (secret.shape[1], secret.shape[0]))  # main.py line 16

    # Embed: cover's (8-k) MSBs kept, secret's k MSBs in the cover's k LSBs
    keep = 0xFF & ~((1 << k) - 1)
    embed = (cover & keep) | (secret >> (8 - k))

    # Decrypt with the original's random all-0s/all-1s padding, seeded
    rng = np.random.default_rng(SEED)
    dec_cover = (embed & keep) | random_pad(embed.shape, k, rng)
    dec_secret = ((embed & ((1 << k) - 1)) << (8 - k)) | random_pad(embed.shape, 8 - k, rng)

    cv2.imwrite(os.path.join(out_dir, 'embed.png'), embed)
    cv2.imwrite(os.path.join(out_dir, 'decrypt_cover.png'), dec_cover)
    cv2.imwrite(os.path.join(out_dir, 'decrypt_secret.png'), dec_secret)

    bits_ok = 100 * np.mean((secret >> (8 - k)) == (dec_secret >> (8 - k)))
    return {
        'cover_vs_embed': (mse(cover, embed), psnr(cover, embed), ssim(cover, embed), maxdiff(cover, embed)),
        'secret_vs_decrypt_secret': (mse(secret, dec_secret), psnr(secret, dec_secret), ssim(secret, dec_secret), maxdiff(secret, dec_secret)),
        'cover_vs_decrypt_cover': (mse(cover, dec_cover), psnr(cover, dec_cover), ssim(cover, dec_cover), maxdiff(cover, dec_cover)),
        'bits_ok': bits_ok,
    }


def fmt(v):
    return 'inf' if v == float('inf') else f'{v:.2f}'


def main():
    results = {k: run_method(k, os.path.join(HERE, f'LSB{k}')) for k in (2, 4)}

    pairs = [
        ('cover_vs_embed', 'Invisibility — cover vs embed (higher = harder to detect)'),
        ('secret_vs_decrypt_secret', 'Secret recovery — secret vs decrypt_secret (higher = better)'),
        ('cover_vs_decrypt_cover', 'Cover recovery — cover vs decrypt_cover (higher = better)'),
    ]

    lines = [
        '# LSB-2 vs LSB-4 — test metrics',
        '',
        'Inputs: `artifacts/lena.png` (cover, 512×512) + `artifacts/lab.png` (secret, 500×500).',
        'Cover resized to 500×500 before embedding (same as `main.py`); metrics that involve',
        'the cover use this resized version. Decrypt uses the original random all-0s/all-1s',
        f'bit padding, seeded ({SEED}) so this run is reproducible: `python testing\\run_test.py`.',
        'LSB-4 is the repo\'s original method; LSB-2 is the new `LSB/` default.',
        '',
        '| comparison | metric | LSB-2 | LSB-4 | better |',
        '|---|---|---|---|---|',
    ]
    metric_names = ['MSE (lower = better)', 'PSNR dB (higher = better)',
                    'SSIM (higher = better)', 'max pixel diff (lower = better)']
    higher_better = [False, True, True, False]
    for key, title in pairs:
        for idx, mname in enumerate(metric_names):
            v2, v4 = results[2][key][idx], results[4][key][idx]
            if v2 == v4:
                winner = 'tie'
            else:
                winner = 'LSB-2' if (v2 > v4) == higher_better[idx] else 'LSB-4'
            lines.append(f'| {title if idx == 0 else ""} | {mname} | {fmt(v2)} | {fmt(v4)} | {winner} |')
    lines += [
        f'| Payload integrity | stored bits recovered % | {results[2]["bits_ok"]:.2f} (2 of 8 bits) | {results[4]["bits_ok"]:.2f} (4 of 8 bits) | tie |',
        '',
        '## Summary',
        '',
        '- **Hiding (cover vs embed): LSB-2 wins** — the stego image is far closer to the',
        '  original cover, so the hidden payload is much harder to notice.',
        '- **Recovery (secret vs decrypt_secret): LSB-4 wins** — it stores twice the bits,',
        '  so the recovered secret is much finer.',
        '- Both methods recover 100% of the bits they store; the difference is purely how',
        '  many cover bits are spent (2 vs 4).',
        '',
        'Result images: `testing/LSB2/` and `testing/LSB4/`, each with `cover.png`,',
        '`secret.png`, `embed.png`, `decrypt_cover.png`, `decrypt_secret.png`.',
    ]
    with open(os.path.join(HERE, 'metric.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
