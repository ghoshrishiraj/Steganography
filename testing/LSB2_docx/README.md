# LSB2_docx — text hidden inside a Word document

A `.docx` is a ZIP of OOXML parts. The channel is chosen from what the
document actually contains, and the payload is wrapped in the versioned
envelope from [`../common/envelope.py`](../common/envelope.py) (magic,
version, length, CRC32) so a damaged payload fails loudly instead of
returning plausible nonsense.

| the document has | channel | how |
|---|---|---|
| one or more usable PNGs | **picture** | the **smallest PNG with enough room** carries the payload in the 2 LSBs of its colour channels |
| no usable PNG | **text layer** | invisible Unicode characters woven between letters — see [`textlayer.py`](textlayer.py) |

Most real Word documents hold no images, so the text layer is the common
path — 26 of 31 real documents in the test corpus used it.

## Scripts

| script | reads | writes |
|---|---|---|
| `make_sample.py` | `../LSB2_image/cover.png` | `sample.docx`, built from scratch |
| `docxcarrier.py` | — | library: guards + picture selection |
| `textlayer.py` | — | library: the invisible-character channel |
| `encryption.py ["text"] [password]` | `sample.docx` | `embed.docx` |
| `decryption.py [password]` | `embed.docx` | `decrypt_text.txt`; prints the text |
| `run_tests.py` | — | 56 checks, no fixtures on disk |

```
python testing\LSB2_docx\make_sample.py
python testing\LSB2_docx\encryption.py "Good Afternoon"
python testing\LSB2_docx\decryption.py
python testing\LSB2_docx\run_tests.py

python testing\LSB2_docx\encryption.py "Good Afternoon" "my passphrase"
python testing\LSB2_docx\decryption.py "my passphrase"
```

## Optional encryption

Passing a password seals the payload with AES-256-GCM (key from scrypt)
before it is hidden — see [`../common/README.md`](../common/README.md).
It costs **44 bytes** of capacity. A damaged carrier and a wrong password
are reported as different failures, and reading an encrypted payload
without a password is refused rather than guessed at.

## Capacity

- **Picture:** `(w x h x 3 x 2 - 36) / 8 - 14` bytes. The 512x512 lena
  carrier holds 196,589 bytes; a 200x150 PNG holds 22,489.
- **Text layer:** one bit per gap between visible characters, so roughly
  **one byte per eight characters of existing text**, minus a 32-bit
  header and 14 bytes of envelope. A real 12 KB memo with 4,877 visible
  characters held 590 bytes (~98 words).

Over-capacity payloads are refused with both numbers quoted. They are
never truncated and the document is never resized.

## Which carriers are accepted

8-bit PNG, colour type 0 (greyscale), 2 (truecolour) or 6
(truecolour + alpha). In an RGBA picture only the colour channels are
used — **alpha is preserved byte-for-byte**.

Deliberately skipped, because re-encoding them would change the colour
model or inflate the part far more than a payload should: palette PNGs,
16-bit PNGs, greyscale+alpha, and anything that is not a PNG (JPEG and
EMF/WMF pictures inside Word are not touched).

`pHYs`, `iCCP`, `sRGB`, `gAMA`, `cHRM`, `tRNS` and text chunks are
carried across verbatim, so the picture keeps its physical size and
colour handling and Word does not re-lay the page out.

## Refused, with a clear message

| document | message |
|---|---|
| password-protected (encrypted OOXML / OLE container) | "open it in Word, remove the password" |
| digitally signed (`_xmlsignatures/` or a signature content type) | "embedding would break the signature" |
| enforced editing protection (`w:documentProtection`) | "remove it in Review > Restrict Editing" |
| a ZIP that is not a Word document (.xlsx/.pptx) | "no word/document.xml" |
| a corrupt ZIP, or not a ZIP at all | "corrupt" / "not a .docx file" |

## What survives, and what does not

Nothing here is a guess — each row is either exercised by `run_tests.py`
or follows directly from the format.

| action | picture channel | text layer |
|---|---|---|
| opening, reading, printing, emailing, copying the file | survives | survives |
| editing text **elsewhere** in the document | survives | survives |
| adding or deleting other pictures | survives | survives |
| **re-saving from Word** | **destroyed** — "compress pictures" is on by default | usually survives (Word keeps format characters) |
| retyping the carrier text, or pasting it as plain text | survives | **destroyed** |
| "Clear formatting", find-and-replace over the text | survives | **destroyed** |
| export to .txt / .rtf / .md, most HTML and PDF exporters | destroyed | **destroyed** |
| Unicode normalisation (NFKC strips U+FEFF) | survives | **destroyed** |
| any image optimiser, or conversion to .doc | **destroyed** | survives |
| embedding a second time | replaced cleanly | replaced cleanly |

"Destroyed" always means the reader **says so** — corruption trips the
CRC and reports "payload failed its checksum"; a wiped carrier reports
"no hidden text found". It never returns a half-recovered string.

## Verified

`run_tests.py` — 44 checks, all passing:

- round trip on ASCII and multibyte UTF-8, both channels
- **multiple carriers**: the smallest picture with room is used; an
  oversized payload moves up to a bigger one; every other part stays
  byte-identical
- **exact capacity**: filling to the last byte works, one byte more is
  refused, on both channels
- **corruption**: a single flipped payload bit, a flipped header bit, a
  wiped tail and JPEG recompression are each caught and reported; a flip
  *outside* the payload is harmless
- **false positives**: 40 clean documents and 40 pure-noise images
  produce zero phantom payloads
- backward compatibility: pre-envelope payloads still decode, and an
  enveloped payload is never shadowed by a legacy one elsewhere
- PNG colour models: palette / 16-bit / greyscale+alpha are skipped;
  RGBA alpha and `pHYs` survive; the picture moves by at most 3 of 255
- text layer: visible text byte-identical after stripping the marks,
  only `word/document.xml` changes, re-embedding replaces rather than
  interleaves, retyping is detected
- reproducibility: identical bytes across runs, timestamps carried over

**Real documents:** all **31** `.docx` files in the author's Downloads
folder round-tripped — 26 via the text layer, 5 via a picture, exactly
one part changed in every case, size change between -7 KB and +22 KB.
They were read in place and never modified.

## Honest limits

- **This hides data; it does not encrypt it.** Anyone who knows the
  layout reads it straight back, and the envelope's magic number makes a
  payload *easier* to find, not harder — reliability was chosen over
  deniability. Encrypt the text first if it must stay secret.
- The text-layer marks are plainly visible to anyone who unzips the
  `.docx` and looks at `word/document.xml`.
- Both channels are detectable by standard steganalysis. This hides from
  a reader, not from an analyst.
- Legacy (pre-envelope) payloads are still accepted, and those have no
  checksum — a legacy read is still the old heuristic and can in
  principle return junk. Anything written by this version is enveloped.
- Only PNG pictures are used. A document whose only images are JPEG or
  EMF/WMF falls through to the text layer.
