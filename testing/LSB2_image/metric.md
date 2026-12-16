# LSB2_image — production LSB-2, image within image (native cover size) — test metrics

Cover: `cover.png` (lena, 512×512) at NATIVE size — never resized.
Header 32 bits in the first 6 pixels (36 LSB slots, 4 unused); payload
starts at pixel 7; capacity 262,138 secret px. Both secrets fit; a
600×600 (360,000 px) probe was rejected: "secret too big: 360000 px > capacity 262138 px for this cover — use a larger cover, never resize".
Seeded (42); reproduce with `python testing\LSB2_image\run_test.py`.
Unlike `../metric.md`, cover metrics here are against the TRUE 512×512
cover (no resized reference exists anymore).

| comparison | metric | secret.png (lab 500x500) | new_secret.png (document 529x149) |
|---|---|---|---|
| Invisibility — cover vs embed | MSE (lower = better) | 2.34 | 1.06 |
|  | PSNR dB (higher = better) | 44.43 | 47.88 |
|  | SSIM (higher = better) | 0.99 | 1.00 |
|  | max pixel diff (lower = better) | 3.00 | 3.00 |
| Secret recovery — secret vs decrypt_secret | MSE (lower = better) | 1330.34 | 1981.53 |
|  | PSNR dB (higher = better) | 16.89 | 15.16 |
|  | SSIM (higher = better) | 0.11 | 0.08 |
|  | max pixel diff (lower = better) | 63.00 | 63.00 |
| Cover recovery — cover vs decrypt_cover | MSE (lower = better) | 3.35 | 1.06 |
|  | PSNR dB (higher = better) | 42.89 | 47.89 |
|  | SSIM (higher = better) | 0.98 | 0.99 |
|  | max pixel diff (lower = better) | 3.00 | 3.00 |
| Payload integrity | stored 2 MSBs recovered % | 100.00 | 100.00 |
| Cover usage | channels written % | 95.4 | 30.1 |

## Summary

- `embed.png` and `decrypt_cover.png` are always 512×512 (cover-native);
  `decrypt_secret.png` returns at the secret's true size — the resize
  distortion of the old resize-based LSB-2 is gone.
- The smaller the secret, the fewer cover channels are touched, so
  invisibility IMPROVES for small secrets (see the document column).
- Same honest limits as `verdict.md`: only the stored 2 MSBs are exact;
  padding fills the rest; steganography, not encryption.
