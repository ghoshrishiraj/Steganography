# LSB-2 vs LSB-4 vs LSB2_image — same secret (lab 500×500), seed 42

Resize methods (the `../run_test.py` pipeline, k=2 and k=4) are measured
against the 500×500 resized cover — their embed has no other valid reference, which is
the production bug. LSB2_image is measured against the TRUE 512×512 cover.
Secret-recovery rows are directly comparable across all three columns.
Reproduce:  `python testing\LSB2_image\compare_methods.py`

| comparison | metric | LSB-2 (resize) | LSB-4 (resize) | LSB2_image (native) | winner |
|---|---|---|---|---|---|
| Invisibility — cover vs embed | MSE (lower = better) | 2.46 | 38.56 | 2.34 | LSB2_image (native) |
|  | PSNR dB (higher = better) | 44.22 | 32.27 | 44.43 | LSB2_image (native) |
|  | SSIM (higher = better) | 0.99 | 0.87 | 0.99 | LSB2_image (native) |
| Secret recovery — secret vs decrypt_secret | MSE (lower = better) | 1330.58 | 77.54 | 1330.34 | LSB-4 (resize) |
|  | PSNR dB (higher = better) | 16.89 | 29.24 | 16.89 | LSB-4 (resize) |
|  | SSIM (higher = better) | 0.11 | 0.59 | 0.11 | LSB-4 (resize) |
| Cover recovery — cover vs decrypt_cover | MSE (lower = better) | 3.50 | 76.59 | 3.35 | LSB2_image (native) |
|  | PSNR dB (higher = better) | 42.69 | 29.29 | 42.89 | LSB2_image (native) |
|  | SSIM (higher = better) | 0.97 | 0.66 | 0.98 | LSB2_image (native) |
| Stego / recovered-cover dimensions |  | 500×500 (secret-shaped — leak) | 500×500 (secret-shaped — leak) | **512×512 (cover-native)** | LSB2_image (native) |

## Reading the table

- **Secret recovery**: LSB2_image matches LSB-2 (resize) to within rounding — the
  serialization changes nothing about payload fidelity; LSB-4 is still the
  recovery king (twice the stored bits).
- **Invisibility / cover recovery**: LSB2_image is the best measured AND the only
  method whose numbers are against the real cover — the resize methods also
  deform the cover geometrically, which MSE/SSIM against their own resized
  reference cannot see.
- Only LSB2_image keeps the cover dimensions in the stego image; both resize
  methods leak the secret's shape.
