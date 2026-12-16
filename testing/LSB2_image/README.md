# LSB2_image — production LSB-2, image within image (native cover size)

Fixes the dimension bug of the earlier `LSB2` test set (since removed):
there the cover was resized to the secret's dimensions, so `embed.png`
leaked the secret's shape and distorted the cover. Here the cover is NEVER
resized — the secret is serialized into the cover's 2 LSBs behind a size
header, and oversized secrets are rejected. Full design rationale:
`verdict.md`. Text payloads: see the sibling `../LSB2_text`.

## Scripts

| script | reads | writes |
|---|---|---|
| `encryption.py [secret_file] [bits] [--password=…] [--raster]` | `cover.png`, `secret.png` (default) | `embed.png` (cover-sized) |
| `decryption.py [bits] [--password=…]` | `embed.png` | `decrypt_cover.png`, `decrypt_secret.png` |
| `run_test.py` | both secrets | all outputs + `metric.md`, plus verification |
| `run_test_lsb4.py` | both secrets, both covers | `lsb4.md` + `renders/`, 160 checks |

`bits` is 2 (default, the verdict layout) or 4 (stores the secret's 4 MSBs in
the cover's 4 LSBs — finer recovery, weaker hiding). Decryption must use the
same `bits` as encryption; a 4-bit embed says so rather than returning noise.
2-bit uses the original 6-pixel header (capacity 262,138 px for this cover);
4-bit uses the v3 header below (262,098 px).

```
python testing\LSB2_image\encryption.py new_secret.png
python testing\LSB2_image\decryption.py
```

`compare_methods.py` additionally benchmarks this method against the old
resize-based LSB-2/LSB-4 pipelines (recomputed in memory) → `compare.md`.

Seeded (42), deterministic, run from anywhere.

## The 4-bit channel (`scatter.py`, v3)

Plain 4-bit substitution writes the secret's nibbles into the cover's low
nibbles in raster order. The residual is `secret_nibble − cover_low_nibble`,
so it prints two things onto the cover: the secret's own arrangement (a
readable ghost, ending on a hard boundary) and the cover's iso-level contours
(rings and waves on any gradient). Three changes remove them, and **all three
are on automatically for 4-bit embeds** — no password, no flags:

```
python testing\LSB2_image\encryption.py secret.png 4
python testing\LSB2_image\decryption.py 4
```

- **whitening** XORs the payload with a SHAKE-256 keystream before writing,
  so what lands in the cover is uniform and independent of the secret —
  values *and* histogram. This is what removes the ghost.
- **placement** spreads the payload over the whole cover instead of a block
  at the top, via a 4-round Feistel bijection with cycle walking. Stateless —
  position *i* is computed from *i*, so no permutation array exists and peak
  memory does not depend on the cover.
- **OPAP** nudges each written channel by ±16 where that lands closer to the
  original. 16 does not touch the low four bits, so the payload is unaffected.

You need all three: whitening alone leaves the cover's contour rings, OPAP
alone leaves the secret's arrangement, and sequential placement leaves a
visible payload boundary. `scatter=False, opap=False, whiten=False`
reproduces the old raster layout for comparison (`--raster` on the CLI).

**2-bit is untouched.** `encrypt(cover, secret, 2)` is byte-for-byte what it
always was, writes no v3 header, and cannot take a password.

### Whitening is not encryption

The whitening keystream and the placement are both derived from a 64-bit
**salt stored in the clear in the header**. Anyone holding the image can
regenerate them and undo both. That is deliberate — it is what makes the
visual improvement free and automatic — but it means the no-password mode
offers no confidentiality whatsoever. It is a visual measure only.

### Optional password

```
python testing\LSB2_image\encryption.py secret.png 4 --password=hunter2
python testing\LSB2_image\decryption.py 4 --password=hunter2
```

A password adds a crypto layer *underneath* the quality layer: the payload is
enciphered with an independent SHAKE-256 keystream keyed by
`scrypt(n=2¹⁴, r=8, p=1)` — the same parameters the .docx and PDF channels
use — and a 64-bit keyed tag is written. Because the quality layer is driven
by the salt alone, adding a password changes *which* bits are written but not
*how*, so the visual result is unchanged (measured: PSNR within 0.02 dB, ΔSSIM
≤ 0.0003).

### Header, integrity and capacity

The v3 header is 46 pixels: 64-bit magic, version, flags, depth, salt, a
CRC32 over the payload as stored, and a tag (zero when there is no password).
`decryption.py` detects the layout itself, so legacy files keep decoding with
no new arguments. Capacity drops by 40 px (262,138 → 262,098).

| what happened | what you see |
|---|---|
| the image was altered after embedding | "this image was damaged after embedding — the payload failed its checksum" |
| password needed, none given | "this image is password-protected — supply the password" |
| wrong password | "wrong password — the payload is intact but did not unlock" |
| password given for an image without one | "this image has no password — leave the password empty" |

The CRC and the tag are separate on purpose, and placement is derived from
the salt and never the password so that stays true — a password-dependent
placement would send a wrong password to the wrong channels and make every
wrong password look like corruption.

Measured comparison against the old 4-bit and against LSB-2, on a textured
and a smooth cover, with renders: `lsb4.md`. It is a real improvement
(+2.4 to +5.5 dB PSNR, visible structure down 5.6–11.8×, secret-pattern
leakage 0.95 → 0.01, payload boundary 2.4–7.5× flatter, peak memory flat at
~3.9 MB for any cover size) and it is still **not invisible** — LSB-2 beats
it by ~8 dB, and the payload remains detectable by standard steganalysis.

## Images

| file | what it is |
|---|---|
| `cover.png` | original cover (copy of `artifacts/lena.png`, 512×512) |
| `secret.png` | secret image (copy of `artifacts/lab.png`, 500×500) |
| `new_secret.png` | second secret (document-style; user-swappable — currently 529×149) |
| `embed.png` | stego image — **always 512×512, must stay PNG** |
| `decrypt_cover.png` | recovered cover — always 512×512 |
| `decrypt_secret.png` | recovered secret — at its TRUE original size |
| `renders/` | `run_test_lsb4.py` output: embeds and ×8 residuals per method, plus the contact sheets referenced by `lsb4.md`. The `smooth_*` cover is generated in code, not a file. Not committed (about 24 MB); run `run_test_lsb4.py` to regenerate it. |

`embed.png` / `decrypt_*.png` hold whichever secret was embedded last
(after `run_test.py`: `new_secret.png`).

## Method

Pixel-aligned layout: a 32-bit header (secret width, height — two 16-bit
big-endian fields, each ≤ 65,535) sits in the 2 LSBs of the first six
pixels (36 slots, 4 unused); the payload (secret's 2 MSBs per channel,
raster order) starts at the seventh pixel. Untouched channels keep the
cover's exact bytes. Fit condition (else the secret is rejected):

    (secret_w × secret_h × 3 × 2) + 36 ≤ cover_w × cover_h × 3 × 2

→ 262,138 secret px max for this 512×512 cover. lab (250,000 px) and the
current document (78,821 px) both fit. Measured numbers: `metric.md`.
