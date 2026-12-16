"""Verify the production LSB-2 pipeline with both secrets and write metric.md.

For each secret (secret.png = lab 500x500, new_secret.png = document 743x228):
  - embed at the cover's NATIVE size, decrypt, and check:
      embed.png keeps the cover's dimensions,
      decrypt_secret.png returns at the secret's true dimensions,
      100% of the stored 2 MSBs are recovered,
      cover channels outside header+payload are byte-identical in embed.png;
  - measure MSE / PSNR / SSIM / max-diff (float64, windowed SSIM as in
    ../run_test.py).
Also confirms the capacity check rejects an oversized secret (600x600 =
360,000 px > 262,138). Seeded (42) — every run reproduces identical files.

The folder's embed.png / decrypt_*.png end up holding the LAST secret run
(new_secret.png). Rerun:  python testing\\LSB2_image\\run_test.py
"""

import os

import cv2
import numpy as np

from encryption import encrypt, BITS, HEADER_PIXELS, HEADER_SLOTS
from decryption import decrypt, SEED

HERE = os.path.dirname(os.path.abspath(__file__))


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


def run_secret(cover, secret_name):
    secret = cv2.imread(os.path.join(HERE, secret_name))
    embed = encrypt(cover, secret)
    rng = np.random.default_rng(SEED)
    dec_cover, dec_secret = decrypt(embed, rng)

    assert embed.shape == cover.shape, 'embed must keep the cover dimensions'
    assert dec_cover.shape == cover.shape, 'decrypt_cover must keep the cover dimensions'
    assert dec_secret.shape == secret.shape, 'decrypt_secret must return the true secret size'
    stored_ok = 100 * np.mean((secret >> (8 - BITS)) == (dec_secret >> (8 - BITS)))
    assert stored_ok == 100.0, 'all stored 2 MSBs must survive'
    cf, ef = cover.reshape(-1), embed.reshape(-1)
    start, n = HEADER_PIXELS * 3, secret.size
    untouched = np.concatenate([cf[HEADER_SLOTS:start] == ef[HEADER_SLOTS:start],
                                cf[start + n:] == ef[start + n:]])
    assert untouched.all(), 'unused cover channels must stay byte-identical'

    cv2.imwrite(os.path.join(HERE, 'embed.png'), embed)
    cv2.imwrite(os.path.join(HERE, 'decrypt_cover.png'), dec_cover)
    cv2.imwrite(os.path.join(HERE, 'decrypt_secret.png'), dec_secret)

    return {
        'dims': f'{secret.shape[1]}x{secret.shape[0]}',
        'used_pct': 100 * (HEADER_SLOTS + n) / cf.size,
        'cover_vs_embed': (mse(cover, embed), psnr(cover, embed),
                           ssim(cover, embed), maxdiff(cover, embed)),
        'secret_vs_decrypt_secret': (mse(secret, dec_secret), psnr(secret, dec_secret),
                                     ssim(secret, dec_secret), maxdiff(secret, dec_secret)),
        'cover_vs_decrypt_cover': (mse(cover, dec_cover), psnr(cover, dec_cover),
                                   ssim(cover, dec_cover), maxdiff(cover, dec_cover)),
        'bits_ok': stored_ok,
    }


def fmt(v):
    return 'inf' if v == float('inf') else f'{v:.2f}'


def main():
    cover = cv2.imread(os.path.join(HERE, 'cover.png'))

    # Capacity rejection: 600x600 = 360,000 px > 262,138 px must be refused
    try:
        encrypt(cover, np.zeros((600, 600, 3), np.uint8))
        raise AssertionError('oversized secret was NOT rejected')
    except SystemExit as e:
        reject_msg = str(e)

    secrets = ['secret.png', 'new_secret.png']          # last run stays on disk
    results = {name: run_secret(cover, name) for name in secrets}

    pairs = [
        ('cover_vs_embed', 'Invisibility — cover vs embed'),
        ('secret_vs_decrypt_secret', 'Secret recovery — secret vs decrypt_secret'),
        ('cover_vs_decrypt_cover', 'Cover recovery — cover vs decrypt_cover'),
    ]
    metric_names = ['MSE (lower = better)', 'PSNR dB (higher = better)',
                    'SSIM (higher = better)', 'max pixel diff (lower = better)']

    lines = [
        '# LSB2_image — production LSB-2, image within image (native cover size) — test metrics',
        '',
        'Cover: `cover.png` (lena, 512×512) at NATIVE size — never resized.',
        'Header 32 bits in the first 6 pixels (36 LSB slots, 4 unused); payload',
        'starts at pixel 7; capacity 262,138 secret px. Both secrets fit; a',
        f'600×600 (360,000 px) probe was rejected: "{reject_msg}".',
        f'Seeded ({SEED}); reproduce with `python testing\\LSB2_image\\run_test.py`.',
        'Unlike `../metric.md`, cover metrics here are against the TRUE 512×512',
        'cover (no resized reference exists anymore).',
        '',
        f'| comparison | metric | secret.png (lab {results["secret.png"]["dims"]}) '
        f'| new_secret.png (document {results["new_secret.png"]["dims"]}) |',
        '|---|---|---|---|',
    ]
    for key, title in pairs:
        for idx, mname in enumerate(metric_names):
            va = results['secret.png'][key][idx]
            vb = results['new_secret.png'][key][idx]
            lines.append(f'| {title if idx == 0 else ""} | {mname} | {fmt(va)} | {fmt(vb)} |')
    lines += [
        f'| Payload integrity | stored 2 MSBs recovered % | '
        f'{results["secret.png"]["bits_ok"]:.2f} | {results["new_secret.png"]["bits_ok"]:.2f} |',
        f'| Cover usage | channels written % | '
        f'{results["secret.png"]["used_pct"]:.1f} | {results["new_secret.png"]["used_pct"]:.1f} |',
        '',
        '## Summary',
        '',
        '- `embed.png` and `decrypt_cover.png` are always 512×512 (cover-native);',
        '  `decrypt_secret.png` returns at the secret\'s true size — the resize',
        '  distortion of the old resize-based LSB-2 is gone.',
        '- The smaller the secret, the fewer cover channels are touched, so',
        '  invisibility IMPROVES for small secrets (see the document column).',
        '- Same honest limits as `verdict.md`: only the stored 2 MSBs are exact;',
        '  padding fills the rest; steganography, not encryption.',
    ]
    with open(os.path.join(HERE, 'metric.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
