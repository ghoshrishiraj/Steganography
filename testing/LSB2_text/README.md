# LSB2_text — text within image (native cover size)

Hides a UTF-8 text string in the cover's 2 LSBs using the same pixel-aligned
layout as `../LSB2_image`, with a 32-bit byte-length header instead of
width/height. The cover is never resized; oversized text is rejected.

Key difference vs image payloads: **text recovery is lossless** — all 8 bits
of every byte are stored, so the recovered string is byte-identical to what
was embedded. No quantization, no padding noise, no OCR needed.

## Scripts

| script | reads | writes |
|---|---|---|
| `encryption.py ["your text"]` | `cover.png` | `embed.png` (cover-sized) |
| `decryption.py` | `embed.png` | `decrypt_text.txt`, `decrypt_cover.png`; prints the text |

```
python testing\LSB2_text\encryption.py "Good Afternoon"
python testing\LSB2_text\decryption.py
```

Default text (no argument): "Good Afternoon". Seeded (42), deterministic,
run from anywhere. `embed.png` must stay PNG — JPEG destroys the payload.

## Method / capacity

32-bit big-endian byte-length header in the 2 LSBs of the first six pixels
(36 slots, 4 unused); text bytes follow from the seventh pixel, MSB-first,
four 2-bit symbols per byte. Untouched channels keep the cover's exact
values. Fit condition (else the text is rejected):

    (text_bytes × 8) + 36 ≤ cover_w × cover_h × 3 × 2

→ 196,603 bytes max for this 512×512 cover. "Good Afternoon" (14 bytes)
touches 72 of 786,432 channels (0.009%) — statistically invisible.

Honest limit: this hides the text (steganography); it does not encrypt it —
anyone who knows the layout can read it back. If the content must stay
secret, encrypt the bytes first, then embed the ciphertext.
