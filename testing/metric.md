# LSB-2 vs LSB-4 — test metrics

Inputs: `artifacts/lena.png` (cover, 512×512) + `artifacts/lab.png` (secret, 500×500).
Cover resized to 500×500 before embedding (same as `main.py`); metrics that involve
the cover use this resized version. Decrypt uses the original random all-0s/all-1s
bit padding, seeded (42) so this run is reproducible: `python testing\run_test.py`.
LSB-4 is the repo's original method; LSB-2 is the new `LSB/` default.

| comparison | metric | LSB-2 | LSB-4 | better |
|---|---|---|---|---|
| Invisibility — cover vs embed (higher = harder to detect) | MSE (lower = better) | 2.46 | 38.56 | LSB-2 |
|  | PSNR dB (higher = better) | 44.22 | 32.27 | LSB-2 |
|  | SSIM (higher = better) | 0.99 | 0.87 | LSB-2 |
|  | max pixel diff (lower = better) | 3.00 | 15.00 | LSB-2 |
| Secret recovery — secret vs decrypt_secret (higher = better) | MSE (lower = better) | 1330.58 | 77.54 | LSB-4 |
|  | PSNR dB (higher = better) | 16.89 | 29.24 | LSB-4 |
|  | SSIM (higher = better) | 0.11 | 0.59 | LSB-4 |
|  | max pixel diff (lower = better) | 63.00 | 15.00 | LSB-4 |
| Cover recovery — cover vs decrypt_cover (higher = better) | MSE (lower = better) | 3.50 | 76.59 | LSB-2 |
|  | PSNR dB (higher = better) | 42.69 | 29.29 | LSB-2 |
|  | SSIM (higher = better) | 0.97 | 0.66 | LSB-2 |
|  | max pixel diff (lower = better) | 3.00 | 15.00 | LSB-2 |
| Payload integrity | stored bits recovered % | 100.00 (2 of 8 bits) | 100.00 (4 of 8 bits) | tie |

## Summary

- **Hiding (cover vs embed): LSB-2 wins** — the stego image is far closer to the
  original cover, so the hidden payload is much harder to notice.
- **Recovery (secret vs decrypt_secret): LSB-4 wins** — it stores twice the bits,
  so the recovered secret is much finer.
- Both methods recover 100% of the bits they store; the difference is purely how
  many cover bits are spent (2 vs 4).

Result images: `testing/LSB2/` and `testing/LSB4/`, each with `cover.png`,
`secret.png`, `embed.png`, `decrypt_cover.png`, `decrypt_secret.png`.

## OCR readability of the text in `decrypt_secret.png`

Ground truth: "Guys! I'm tired:)" (handwriting-style font, bottom right).
Measured with `python testing\ocr_check.py` (EasyOCR, CPU) and the Windows
built-in OCR engine; Google Lens result reported by the user.

| OCR engine | original secret | LSB-4 recovered | LSB-2 recovered |
|---|---|---|---|
| Windows OCR (classical) | garbled | garbled | nothing recognized |
| EasyOCR (deep learning; since removed) | "Guys Im tired:)" (conf 0.75) | "Guysi Im tired )" (conf 0.60) | "Gwy Im tiea)" (conf 0.25) |
| **PaddleOCR PP-OCRv6 (installed)** | "Guys! I'm tired:'" (conf 0.91) | **"Guys! I'm tired:')" (conf 0.99)** | **"Guys! I'm tired.)" (conf 0.95)** |
| Google Lens (large vision model) | reads perfectly | reads perfectly | reads perfectly |

Takeaway (updated after switching to PaddleOCR): PaddleOCR is effectively
Lens-class on these images — it reads the LSB-2 recovery near-perfectly
(one punctuation slip) where EasyOCR garbled words and Windows OCR read
nothing. With PaddleOCR or Lens as the reader, the LSB-2 OCR penalty
essentially disappears.

### Second test — document-style secret (`LSB2/new_secret.png`)

Ground truth: "10362847 VEISK 22I" (machine-printed, black on white).

| OCR engine | original new_secret | LSB-2 recovered |
|---|---|---|
| EasyOCR (since removed) | "10362847 VEISE 22I" (misreads K→E) | "10362847 VEISR 221" (misreads K→R, I→1) |
| **PaddleOCR PP-OCRv6 (installed)** | **"10362847 VEISK 22I" (conf 0.99)** | **"10362847 VEISK 22I" (conf 0.99)** |
| Google Lens | reads perfectly | **reads perfectly** (user-verified) |

Note: EasyOCR misreads the *clean original*, so its errors reflect the
engine's own ceiling, not steganography loss. Google Lens recovered the
exact text from the LSB-2 output. For machine-printed text, LSB-2 recovery
is OCR-equivalent to the source when read with a Lens-class model.
