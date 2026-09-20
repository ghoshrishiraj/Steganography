# StegoUI — localhost web UI for LSB-2 steganography

Single-page web app for both pipelines:

- **Image in Image** — `testing/LSB2_image` (secret image serialized into the
  cover's 2 LSBs; cover keeps its native size; oversized secrets rejected)
- **Text in Image** — `testing/LSB2_text` (UTF-8 text, lossless recovery)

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

`bits` (image endpoints only) selects the LSB depth: `2` (default — better
hiding) or `4` (better recovery). Verify must use the same depth the image
was embedded with; the UI exposes this as the 2-bit / 4-bit selector.

Errors: HTTP 400/500 with `{error: message}`.

Honest limits (same as the pipelines):

- This hides data, it does not encrypt it — anyone who knows the layout can
  read it back.
- The layout has no magic marker, so Verify on an image that never went
  through Embed usually errors ("invalid header") but can occasionally
  return garbage instead — an inherent limit of the current header format
  (a future format revision could add an authentication marker).
