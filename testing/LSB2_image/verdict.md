# Final verdict — pixel-aligned layout (production LSB-2)

Keep the cover at native size; flatten the secret's 2-MSB-per-channel
payload, prefix a 32-bit width/height header (two 16-bit fields — width
and height each limited to 65,535), embed in the cover's 2 LSBs, and
reject secrets exceeding the calculated capacity — 262,138 pixels for a
512×512 RGB/BGR cover. The 32-bit header is stored in the first six
pixels. Those pixels provide 36 LSB slots, of which four are unused; the
payload begins at the seventh pixel. The general fit condition is:

    (secret_w × secret_h × 3 × 2) + 36  ≤  cover_w × cover_h × 3 × 2

Honest limits: only the stored 2 MSBs come back exactly — the secret's
lower 6 bits are quantized away, and the 2 LSBs of the cover channels
used for the header and payload are replaced; unused channels and pixels
remain unchanged. Removing the resize eliminates geometric degradation
only; 2-MSB secret quantization and ≤3-level cover changes remain. And
this is steganography (hiding, no key) — not encryption.

Capacity check: 512×512×3×2 = 1,572,864 bits; 1,572,864 − 36 = 1,572,828
usable → ⌊1,572,828 / 6⌋ = 262,138 secret pixels.

Implementation: `encryption.py` / `decryption.py` in this folder; verified
run + metrics in `metric.md` (regenerate with `python testing\LSB2_image\run_test.py`).
