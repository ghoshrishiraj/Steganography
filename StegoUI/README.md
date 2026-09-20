# StegoUI — localhost web UI for LSB-2 steganography

Single-page web app. Pick a mode from the dropdown, then Embed or Verify:

- **Image in Image** — `testing/LSB2_image` (secret image serialized into the
  cover's 2 or 4 LSBs; cover keeps its native size; oversized secrets rejected)
- **Text in Image** — `testing/LSB2_text` (UTF-8 text, lossless recovery)
- **Text in Word (.docx)** — `testing/LSB2_docx` (hidden in the smallest
  picture with enough capacity, otherwise as invisible characters in the
  text itself; every other part left byte-identical)
- **Text in PDF** — `testing/LSB2_pdf` (text hidden in the PDF's carrier
  image, replaced in place; page text, layout and every other object
  preserved in content — the file is rewritten by qpdf, so byte offsets
  and object numbers change)

The two document modes work identically: upload the file, type the text,
Embed → download; upload it back, Verify → the text comes out byte-exact.
Both take an optional password.

The server imports the `encrypt` / `decrypt` functions straight from those
folders — no algorithm code is duplicated here. It needs the repo's
existing cv2/numpy plus `pikepdf`, `jpeglib` and `cryptography` for the
document modes (`pip install pikepdf jpeglib cryptography`); the two
image modes run on stdlib `http.server` and cv2/numpy alone.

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
| `POST /api/docx/embed` | `{doc, text, password?}` | `{doc, name, preview, stats, note}` |
| `POST /api/docx/verify` | `{doc, password?}` | `{text, preview, stats}` |
| `POST /api/pdf/embed` | `{doc, text, password?}` | `{doc, name, preview, stats, note, added_carrier}` |
| `POST /api/pdf/verify` | `{doc, password?}` | `{text, preview, stats}` |

`bits` (image endpoints only) selects the LSB depth: `2` (default — better
hiding) or `4` (better recovery). Verify must use the same depth the image
was embedded with; the UI exposes this as the 2-bit / 4-bit selector.

`password` (document endpoints only) is optional. Supplied and non-empty,
the payload is sealed with AES-256-GCM before it is hidden; absent or
empty means hide without encrypting. An empty string is treated as
absent, so a blank box in the UI does the obvious thing.

Errors: HTTP 400/500 with `{error: message}`.

## Encryption

Steganography hides that a message exists; it does nothing to stop
whoever finds it from reading it. The Word and PDF modes have an optional
**Password** field that closes that gap: the text is encrypted with
AES-256-GCM (key derived from the password with scrypt) before it goes
into the carrier. Format details are in
[`../testing/common/README.md`](../testing/common/README.md).

It costs 44 bytes of capacity, and the three failure modes stay distinct
so a bad outcome is diagnosable:

| what you see | what it means |
|---|---|
| "payload failed its checksum" | the file was modified after embedding |
| "wrong password" | the file is intact, the password is not |
| "this payload is encrypted — supply the password" | you left the box blank |

There is no recovery without the password. Encryption does not hide that
a payload is present, and the ciphertext length still leaks the message
length.

## Tests

```
python StegoUI\run_tests.py
```

52 integration checks over real HTTP against a live server: every mode
round-trips, encrypted and plaintext payloads, wrong/missing passwords,
legacy pre-envelope payloads, corruption, every rejection path returning
a readable 400 rather than a 500, and — for PDFs that need an added
carrier — that the response flags it, that the warning names both costs,
and that every page still renders pixel-identically through the API.

Honest limits (same as the pipelines):

- Hiding is not encrypting. Without a password, anyone who knows the
  layout reads the text straight back. With one, the text is protected —
  but the fact that a payload exists is still visible and its length
  still leaks. Both channels are detectable by standard steganalysis.
  This hides from a reader, not from an analyst.
- **Word** works when its text or images provide sufficient capacity: a
  suitable PNG with room carries the payload in the least significant
  bits of the smallest fitting picture; otherwise it goes into the text
  as invisible characters, if text capacity allows (≈ one byte per eight
  visible characters). Retyping the text or pasting it as plain text
  strips those characters.
- **PDF** prefers a real 8-bit RGB image: lossless ones take the payload
  in their samples, JPEGs are edited in the DCT domain and stay JPEGs.
  Cross-reference and object streams, indirect lengths, and multiple
  images are handled. Signed and encrypted PDFs are rejected with a
  clear message.
- **A PDF with no picture — or none with room — gets a carrier image
  added.** It is never drawn, so every page renders exactly as before
  (verified pixel-for-pixel by two engines). The UI says so, because it
  is a different bargain: the carrier is easy to spot in the file
  structure, and anything that rebuilds the PDF takes the payload with
  it. See [`../testing/LSB2_pdf/README.md`](../testing/LSB2_pdf/README.md).
- Re-saving the document from Word, or running a PDF through an
  optimizer/print-to-PDF, recompresses the picture and destroys the
  payload. Verify detects a missing, invalid, or corrupted payload and
  says so; it cannot tell you which process destroyed it. It never
  returns partially recovered text.
- The two **image** modes (`Image in Image`, `Text in Image`) predate the
  envelope and still have no magic marker or checksum: Verify on a file
  that never went through Embed is detected heuristically, so a lucky
  carrier could yield a short run of junk. They have no encryption
  option either.
- Requires `pikepdf`, `jpeglib` and `cryptography` for the document
  modes, on top of the repo's existing cv2/numpy.
