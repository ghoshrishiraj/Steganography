# Steganography

Hide an image or a piece of text inside an ordinary-looking carrier file
(a PNG, a Word document or a PDF) and get it back out intact. The project
started as a set of image-in-image scripts with quality metrics and grew
into tested LSB pipelines with a small localhost web UI, **StegoUI**.

## Modes

| mode | carrier | how it hides the payload |
|---|---|---|
| Image in Image | PNG | the secret image's most significant bits go into the cover's 2 least significant bits (default) or 4 |
| Text in Image | PNG | UTF-8 text in the cover's least significant bits; recovered byte-exact |
| Text in Word (.docx) | .docx | in the least significant bits of a suitable picture in the document, or, if none has room, as invisible characters in the text |
| Text in PDF | .pdf | in the samples of a lossless image, or in the DCT coefficients of a JPEG so it stays a JPEG. A PDF with no usable image gets an extra carrier image that is never drawn, so the pages render unchanged |

The cover keeps its original size, and a secret that does not fit is
rejected, never resized. A stego image must stay PNG: re-saving it as JPEG
destroys the payload.

The algorithms live in [`testing/`](testing/), one folder per mode, each
with its own README:
[`LSB2_image`](testing/LSB2_image/README.md),
[`LSB2_text`](testing/LSB2_text/README.md),
[`LSB2_docx`](testing/LSB2_docx/README.md),
[`LSB2_pdf`](testing/LSB2_pdf/README.md).

## How it fits together

Each arrow is a real call in the code. The browser talks to one server,
which hands each request to that mode's `encryption.py` (Embed) or
`decryption.py` (Verify). Both files in a pair call the same helpers, so
each pair is one box. Every folder has its own pair with the same names,
so the server loads them by file path rather than with `import`.

```mermaid
flowchart TD
    user(["Browser"]) -->|"upload, Embed or Verify"| server["StegoUI/server.py<br/>JSON API on localhost"]
    server --> img["LSB2_image/<br/>encryption.py<br/>decryption.py"]
    server --> txt["LSB2_text/<br/>encryption.py<br/>decryption.py"]
    server --> dx["LSB2_docx/<br/>encryption.py<br/>decryption.py"]
    server --> pd["LSB2_pdf/<br/>encryption.py<br/>decryption.py"]
    img -->|"4-bit only"| scatter["scatter.py<br/>whiten, spread,<br/>optional password"]
    dx & pd --> common["testing/common<br/>shared codecs"]
```

Text in Image and 2-bit Image in Image use no shared code. The two
document modes do:

**Word**

```mermaid
flowchart TD
    dx["LSB2_docx/<br/>encryption.py<br/>decryption.py"]
    dx --> env["common/envelope.py<br/>CRC32, AES-256-GCM"]
    dx -->|"fallback"| tl["textlayer.py<br/>invisible characters"]
    dx --> dxC["docxcarrier.py<br/>finds a PNG with room"]
    dx --> lsb["common/lsbbytes.py<br/>bytes in pixel LSBs"]
    dxC --> lsb
    dxC --> png["common/pngtools.py<br/>PNG re-encoding"]
```

**PDF**

```mermaid
flowchart TD
    pd["LSB2_pdf/<br/>encryption.py<br/>decryption.py"] --> pdC["pdfcarrier.py<br/>finds and rewrites an image"]
    server["StegoUI/server.py"] -->|"carrier preview"| pdC
    pd --> env["common/envelope.py<br/>CRC32, AES-256-GCM"]
    pdC -->|"lossless image"| lsb["common/lsbbytes.py<br/>bytes in pixel LSBs"]
    pdC -->|"JPEG"| dct["common/jpegdct.py<br/>bytes in JPEG DCT"]
    pdC -->|"no image with room"| syn["synthetic.py<br/>adds a carrier image"]
    syn --> lsb
```

All algorithm folders are under [`testing/`](testing/). Outside the app:

- [`StegoUI/run_tests.py`](StegoUI/run_tests.py) loads `server.py` in the
  same process and tests it over HTTP.
- [`testing/LSB2_image/run_test.py`](testing/LSB2_image/run_test.py) and
  [`run_test_lsb4.py`](testing/LSB2_image/run_test_lsb4.py) compute MSE,
  PSNR and SSIM and write them to `metric.md` and `lsb4.md`.
- The top-level scripts (`main.py`, `psnr.py`, `ssim.py`, `mse_val.py`, …)
  are the original version and run on their own.

## Optional encryption

Steganography hides that a message exists. It does not stop someone who
finds the message from reading it. To protect the content as well, give a
password:

- **Word and PDF:** the text is encrypted with **AES-256-GCM**, using a key
  derived from the password with scrypt. A wrong password, a missing
  password and a modified file each produce a different error message.
  Format details: [`testing/common/README.md`](testing/common/README.md).
- **4-bit Image in Image:** the payload is encrypted with a scrypt-keyed
  SHAKE-256 keystream plus a keyed tag.
- **2-bit Image in Image and Text in Image** do not take a password.

Encryption does not hide that a payload is present, and the payload's length
still shows. Standard steganalysis can detect every mode.

## Quality metrics

Image embedding is measured against the original cover with:

- **MSE**: mean squared error per pixel (lower is better)
- **PSNR**: peak signal-to-noise ratio, in dB (higher is better)
- **SSIM**: structural similarity (closer to 1 is better)

[`testing/LSB2_image/run_test.py`](testing/LSB2_image/run_test.py) writes
these to [`metric.md`](testing/LSB2_image/metric.md).
[`run_test_lsb4.py`](testing/LSB2_image/run_test_lsb4.py) writes the 2-bit
vs 4-bit comparison to [`lsb4.md`](testing/LSB2_image/lsb4.md). The original
standalone scripts are [`psnr.py`](psnr.py), [`ssim.py`](ssim.py) and
[`mse_val.py`](mse_val.py).

## Install

Python 3 with:

```
pip install opencv-python numpy pikepdf jpeglib cryptography pillow pypdfium2
```

The image modes need only `opencv-python` and `numpy`. Word and PDF also
need `pikepdf`, `jpeglib` and `cryptography`. The test suite also needs
`pillow` and `pypdfium2`.

## Run StegoUI

```
python StegoUI/server.py          # http://localhost:8000, Ctrl+C to stop
python StegoUI/server.py 9000     # another port
python StegoUI/server.py --up     # start in the background
python StegoUI/server.py --down   # stop it
```

Open the page, pick a mode, then **Embed** (upload a carrier, add the
secret, download the result) or **Verify** (upload a stego file to get the
secret back). The JSON API and each mode's limits are documented in
[`StegoUI/README.md`](StegoUI/README.md).

## Tests

```
python StegoUI/run_tests.py                 # integration tests over HTTP; starts its own server
python testing/LSB2_docx/run_tests.py       # Word pipeline
python testing/LSB2_pdf/run_tests.py        # PDF pipeline
python testing/LSB2_image/run_test.py       # image pipeline + metric.md
```

`StegoUI/run_tests.py` runs every mode end to end through the HTTP API:
round trips with and without a password, wrong and missing passwords,
corrupted files, and every rejection path returning a readable error.

## Original scripts

The top-level scripts are the project's first version: [`main.py`](main.py)
(4-bit image-in-image), noise attacks
([`gaussian_noise.py`](gaussian_noise.py),
[`saltandprepper_noise.py`](saltandprepper_noise.py)) with their decoders,
histogram comparisons, and the metric scripts above. Sample images are in
[`artifacts/`](artifacts/).
