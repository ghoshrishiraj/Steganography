# StegoUI — localhost web UI for LSB-2 steganography

Single-page web app. Pick a mode from the dropdown, then Embed or Verify:

- **Image in Image** — `testing/LSB2_image` (secret image serialized into the
  cover's 2 or 4 LSBs; cover keeps its native size; oversized secrets rejected)
- **Text in Image** — `testing/LSB2_text` (UTF-8 text, lossless recovery)
- **Text in Word (.docx)** — `testing/LSB2_docx` (hidden in a picture if the
  document has one, otherwise as invisible characters in the text itself;
  every other part left byte-identical)
- **Text in PDF** — `testing/LSB2_pdf` (text hidden in the PDF's carrier
  image, replaced in place; page text, layout and all other objects preserved)

The two document modes work identically: upload the file, type the text,
Embed → download; upload it back, Verify → the text comes out byte-exact.

The server imports the `encrypt` / `decrypt` functions straight from those
folders — no algorithm code is duplicated here. Zero new dependencies
(stdlib `http.server` + the repo's existing cv2/numpy).

## Run

```
python StegoUI\server.py          # http://localhost:8000
python StegoUI\server.py 9000     # custom port
```

## Using it

1. Pick a mode: **Image in Image** or **Text in Image**.
2. Pick an action: **Embed** or **Verify**.
   - *Image in Image · Embed*: upload cover + secret → **Embed** → shows the
     embedded (stego) image with a download link.
   - *Image in Image · Verify*: upload the embedded image → **Verify** →
     shows the decrypted cover and decrypted secret.
   - *Text in Image · Embed*: upload cover + type the text → **Embed**.
   - *Text in Image · Verify*: upload the embedded image → **Verify** →
     shows the recovered text (byte-exact) and the decrypted cover.

Capacity violations and non-stego uploads come back as readable error
messages (e.g. "secret too big: … use a larger cover, never resize").

**The stego image must stay PNG** — re-saving it as JPEG destroys the payload.

## API (for the future production build)

JSON in/out; images travel as base64 PNG data URLs.

| endpoint | body | response |
|---|---|---|
| `POST /api/image/embed` | `{cover, secret, bits?}` | `{embed, stats}` |
| `POST /api/image/verify` | `{embed, bits?}` | `{cover, secret, stats}` |
| `POST /api/text/embed` | `{cover, text}` | `{embed, stats}` |
| `POST /api/text/verify` | `{embed}` | `{text, cover}` |
| `POST /api/docx/embed` | `{doc, text}` | `{doc, name, preview, stats}` |
| `POST /api/docx/verify` | `{doc}` | `{text, preview, stats}` |
| `POST /api/pdf/embed` | `{doc, text}` | `{doc, name, preview, stats}` |
| `POST /api/pdf/verify` | `{doc}` | `{text, preview, stats}` |

`bits` (image endpoints only) selects the LSB depth: `2` (default — better
hiding) or `4` (better recovery). Verify must use the same depth the image
was embedded with; the UI exposes this as the 2-bit / 4-bit selector.

Errors: HTTP 400/500 with `{error: message}`.

Honest limits (same as the pipelines):

- This hides data, it does not encrypt it — anyone who knows the layout can
  read it back.
- The layout has no magic marker, so Verify on a file that never went
  through Embed is detected heuristically: an implausible length or
  non-text bytes are rejected ("no hidden text found"), but a lucky
  carrier could still yield a short run of junk. A format revision with
  an authentication marker would close this properly — at the cost of
  invalidating files embedded with the current format.
- **Word** works with or without pictures: a PNG carries the payload in
  its pixels; a text-only document carries it as invisible characters in
  the text (capacity ≈ one byte per eight visible characters). Retyping
  or pasting the text as plain text strips those characters.
- **PDF** needs an 8-bit RGB image, and JPEG images are fine — they are
  decoded and stored losslessly (visually identical; the smallest
  suitable image is chosen so the file barely grows). Encrypted PDFs,
  cross-reference/object streams, and CMYK/greyscale images are rejected
  with a clear message. A PDF with no image at all cannot be used.
- Re-saving the document from Word, or running a PDF through an
  optimizer/print-to-PDF, recompresses the picture and destroys the
  payload.
