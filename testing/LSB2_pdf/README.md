# LSB2_pdf — text hidden inside a PDF

The PDF is only the envelope. One image object is rewritten in place;
the payload is wrapped in the versioned envelope from
[`../common/envelope.py`](../common/envelope.py) (magic, version, length,
CRC32), so a damaged payload fails loudly instead of returning plausible
nonsense.

When the document has **no image to rewrite** — which is most real PDFs
— a carrier image is created and attached without ever being painted on
a page. That channel is weaker than the other two and is described in
full under [Text-only PDFs](#text-only-pdfs-a-carrier-that-is-never-drawn)
below; read it before relying on it.

**PDF parsing is done by pikepdf/qpdf, not by regular expressions.** The
earlier prototype pattern-matched the raw bytes, which worked on simple
files and quietly failed on real ones: it could not follow an indirect
`/Length`, could not see objects packed into object streams, and rebuilt
the cross-reference table by hand — correct only for classic xref
tables. All of that is now qpdf's job.

## Three kinds of carrier

| kind | how the payload is stored | cost |
|---|---|---|
| **lossless** (Flate/LZW/RunLength) | 2 LSBs of the real samples, after qpdf undoes any predictor | a sample moves by at most 3 of 255 |
| **JPEG** (`/DCTDecode`) | LSBs of DCT coefficients with \|c\| >= 2; re-emitted **as a JPEG** | max pixel error ~20, mean well under 0.1 on a photo |
| **synthetic** (added by us) | 2 LSBs of a new `/FlateDecode` image that is never drawn | the page is untouched; the file grows ~1 KB and gains an object |

Preference order is exactly that: a real lossless image, then a real
JPEG, and a synthetic carrier only when the document has nowhere to put
the payload. Real images are preferred because they are already in the
file — using one leaves nothing new for anyone to find. Within a kind,
the **smallest image with enough room** is used.

"Nowhere to put it" means **either** no usable image at all **or** no
usable image with enough capacity. Both are the same situation from the
payload's point of view. One real file in the corpus below is exactly
why: its only image is a 66x53 JPEG holding 69 bytes, which takes a
33-byte message fine but not the same message sealed — AES-256-GCM's
44-byte overhead pushes it to 77. Refusing that, while accepting the
identical text unencrypted, would have been a strange rule.

### Why JPEG is no longer converted to Flate

The previous version decoded a JPEG carrier and stored the pixels back
as a raw Flate stream. That worked, but it replaced a compressed object
with an uncompressed one — a large and obvious change. JPEG payloads now
live in the quantised DCT coefficients
([`../common/jpegdct.py`](../common/jpegdct.py)), so the object stays a
JPEG and the file barely moves (+20 bytes on a 12 KB fixture, **+0 KB**
on a real 3.2 MB scanned bill).

The coefficient set `|c| >= 2` is invariant under LSB replacement —
`(|c| & ~1) | bit` is still `>= 2` — so the reader rebuilds the identical
list with no side information. DC coefficients and coefficients in
`{-1, 0, 1}` are never touched.

## Text-only PDFs: a carrier that is never drawn

Most real PDFs are text only — résumés, invoices, reports, statements.
For those, [`synthetic.py`](synthetic.py) builds a lossless 8-bit RGB
`/FlateDecode` image sized to the payload and attaches it to the
document **without painting it on any page**. No content stream is
touched, so nothing a reader sees changes. The payload then rides in its
samples through the same codec, the same envelope, the same optional
AES-256-GCM.

### Where it is attached, and why twice

qpdf garbage-collects any object the document tree cannot reach, so the
image cannot simply be dropped into the file — and an object that
*nothing points at* is the first thing any cleanup pass discards. It is
referenced twice:

1. **the document catalog's `/PieceInfo`**, as
   `/PieceInfo /STGO << /LastModified … /Private ‹image› >>`.

   This is the anchor that matters. `/PieceInfo` is the mechanism the
   PDF specification provides for an application to keep its own private
   data inside a file (ISO 32000-1 §14.5, *page-piece dictionaries*);
   Illustrator and InDesign use it for exactly this. It is defined as
   data a processor must neither interpret nor render, which makes it
   both safe and durable — a tool that preserves document structure
   preserves `/PieceInfo`, because discarding it is how you break
   another application's round-trip data. **The carrier is owned, not
   orphaned.**

2. the first page's `/Resources` `/XObject` dictionary, under `/STGO0` —
   the natural home for an image XObject, and a second path to the same
   object.

Reference (2) alone would not be enough: "remove unused resources" walks
the content streams, sees that nothing paints `/STGO0`, deletes the
entry, and the object is collected on the next save. Reference (1) alone
is enough and survives that. Keeping both means a sanitiser that strips
unknown `/PieceInfo` applications still leaves the resource path intact.
All three cases are tested: strip either one and the payload survives;
strip both and the reader says the payload is gone.

`/LastModified` is required in a page-piece data dictionary. It is a
fixed timestamp rather than the current time, because two embeds of the
same text must produce identical bytes. A constant date is its own small
tell, and is the price of that.

Another application's `/PieceInfo` entries are left untouched — added
alongside, and removed without taking them — which is tested too.

### How it is marked

The image stream carries a private `/STGO 1` key, so the reader never
has to guess whether an image is a deliberate carrier or a picture whose
low bits happen to decode. The generic image scan finds the image on its
own regardless, so a tool that strips the private key does not cost you
the payload — the mark makes extraction **reliable**, not **possible**.

### Sizing

Square, quantised to multiples of 8 pixels, minimum 16x16, ceiling
2048x2048 (~3 MB of payload, refused past that). A 14-byte message gets
a 16x16 carrier and costs **+807 bytes** of file; 20,000 bytes gets
168x168 and a 29 KB file. The image is a deterministic gradient, so two
embeds of the same text produce identical bytes.

### What this channel costs you

- **It is structurally detectable, and not trying not to be.** `/STGO`
  in the catalog, `/STGO0` in a `/Resources` dictionary and `/STGO` on
  the image are a signature. A document with no visible pictures that
  nonetheless contains an unpainted RGB image is already odd; the marker
  makes it plainly readable. This hides a message from someone reading
  the document, not from someone inspecting it.
- **Some tools will still take it.** Being owned by `/PieceInfo` means
  ordinary saves, rewrites, linearisation and resource pruning leave it
  alone. What removes it: anything that *rebuilds* the document rather
  than editing it — print-to-PDF, rasterising, converting through
  another format — and sanitisers that deliberately strip private
  application data, which some redaction tools do on purpose. "Reduce
  file size" varies by implementation.
- **The file grows and gains an object.** Median +905 bytes across the
  real corpus below.

## Scripts

| script | reads | writes |
|---|---|---|
| `make_sample.py` | `../LSB2_image/cover.png` | `sample.pdf` |
| `pdfcarrier.py` | — | library: guards, carrier selection, rewrite |
| `synthetic.py` | — | library: the carrier for text-only PDFs |
| `render_check.py` | — | test helper: PDFium + MuPDF page rasters |
| `encryption.py ["text"] [password]` | `sample.pdf` | `embed.pdf` |
| `decryption.py [password]` | `embed.pdf` | `decrypt_text.txt`; prints the text |
| `run_tests.py` | — | 96 checks, no fixtures on disk |

```
python testing\LSB2_pdf\make_sample.py
python testing\LSB2_pdf\encryption.py "Good Afternoon"
python testing\LSB2_pdf\decryption.py
python testing\LSB2_pdf\run_tests.py

python testing\LSB2_pdf\encryption.py "Good Afternoon" "my passphrase"
python testing\LSB2_pdf\decryption.py "my passphrase"
```

Requires `pikepdf`; JPEG carriers additionally require `jpeglib`, and
passwords require `cryptography`. `run_tests.py` additionally needs
`pypdfium2` and `PyMuPDF` to verify rendering, and skips those checks
loudly if either is missing.

## Optional encryption

Passing a password seals the payload with AES-256-GCM (key from scrypt)
before it is hidden — see [`../common/README.md`](../common/README.md).
It costs **44 bytes** of capacity, which matters most on a JPEG carrier:
a 320x240 JPEG holds 454 bytes plain, 410 sealed.

## Which images are accepted

8-bit RGB — `/DeviceRGB`, `/CalRGB`, or `/ICCBased` with `/N 3` —
compressed with Flate, LZW, RunLength or DCT (or stored raw).

Skipped, deliberately: image masks and `/SMask` `/Mask` targets (changing
them would alter transparency), greyscale and CMYK, 1/2/4/16-bit,
JPX (JPEG 2000), CCITT and JBIG2, and JPEGs with a chained filter.
CMYK/YCCK JPEGs are rejected by the DCT codec itself.

## What changes in the file

Only the chosen image object's data is rewritten. Every other object
keeps its contents — page content streams come out byte-identical — but
**the file is rewritten by qpdf**, so byte offsets and the
cross-reference layout are regenerated and object numbers may change.
The output is not a byte-for-byte superset of the input; that would need
an incremental update, which this does not do.

The save deliberately uses `compress_streams=False`. qpdf's default
deflates every stream it can, which on one real file that stored its
images uncompressed cut **7,503 KB down to 154 KB** — nothing was lost,
but a 98% size drop is about the loudest tell a steganographic tool
could leave. Untouched streams now keep their producer's exact encoding,
and the carrier is re-encoded the way it was found.

## Refused, with a clear message

| document | message |
|---|---|
| encrypted / password-protected | "this PDF is password-protected" |
| digitally signed (`/SigFlags`, a `/Sig` field, or `/Perms`) | "embedding would invalidate the signature" |
| payload past the 2048x2048 synthetic ceiling (~3 MB) | "past the ceiling — embed it in a PDF that already has a picture" |

**Signed documents are refused, never given a synthetic carrier.** Any
modification invalidates the signature, and adding an object is a
modification like any other — the text-only path does not change that.

Capacity is no longer a refusal from `embed_bytes`. "No usable image"
and "no image with enough room" both raise from `pdfcarrier.pick()` —
`NoUsableImage` and `InsufficientCapacity`, both subclasses of `NoRoom`
— and `NoRoom` is what triggers the synthetic fallback. Call `pick()`
directly and you still get the precise reason, including which image
was the roomiest and what it held.

A truncated or damaged PDF is not refused outright — qpdf reconstructs
what it can find and the result is embedded into. The output is a valid
PDF that round-trips, but it is qpdf's repair of the input rather than
the input.

## What survives, and what does not

| action | lossless | JPEG | synthetic |
|---|---|---|---|
| opening, reading, printing, emailing, copying | survives | survives | survives |
| annotating, filling a form, appending pages | survives | survives | survives |
| a plain save/reopen through pikepdf or qpdf | survives | survives | survives (tested to 3 round trips) |
| rewriting into object streams | survives | survives | survives |
| **"remove unused resources"** | survives | survives | survives *via `/PieceInfo`* |
| stripping private application data | survives | survives | survives *via the `/Resources` entry* |
| **"Reduce file size" / optimise / linearise** | **destroyed** | **destroyed** | varies by tool |
| **print-to-PDF, or any re-render** | **destroyed** | **destroyed** | **destroyed** |
| converting to Word/images and back | **destroyed** | **destroyed** | **destroyed** |
| downsampling or re-encoding the images | **destroyed** | **destroyed** | n/a — it is never drawn |
| embedding a second time | replaced cleanly | replaced cleanly | replaced cleanly, never stacked |

As with Word, "destroyed" means the reader **says so**: a modified
carrier trips the CRC ("payload failed its checksum"), a re-encoded or
removed one reports "no hidden text found". It never returns a
half-recovered string. What it cannot tell you is *which* process did
it — only that the payload is missing, invalid or corrupt.

The synthetic carrier is still the most fragile of the three. The other
two hide in something the document needs; this one hides in an object
the document does not use, kept alive by a structure that says "an
application put this here". That is a real claim on the object, and much
stronger than leaving it orphaned — but it is not the same as being
needed.

## Verified

`run_tests.py` — **96 checks, all passing**.

Real-image carriers (unchanged by the text-only work):

- round trip on ASCII and multibyte UTF-8, on both carrier kinds
- **JPEG stays a JPEG**: still a `/DCTDecode` stream, +20 bytes, mean
  pixel error 0.020
- **structures**: xref streams + object streams (object streams survive
  the rewrite), indirect `/Length`, multi-page documents
- **multiple images**: the smallest with room is chosen, an oversized
  payload moves up, lossless beats a smaller JPEG, every other image is
  untouched, and the reader searches all of them
- **exact capacity** on both carrier kinds; one byte over moves to a
  synthetic carrier and leaves the original image byte-identical
- **corruption**: flipped payload bit, flipped header bit, a corrupted
  JPEG payload and JPEG re-encoding are each caught and reported
- **false positives**: 30 unrelated real-ish images produce none
- **size stability**: a raw-image PDF drifts <0.02%, a compressed one <5%
- guards: encrypted, signed, truncated and non-PDF inputs
- page content streams byte-identical; output reproducible across runs

The synthetic carrier, held to a harder standard because it adds an
object to the file:

- **every page rendered by two independent engines, before and after,
  compared pixel for pixel** — PDFium (the engine Chromium uses for
  PDFs, via `pypdfium2`) and MuPDF (via PyMuPDF). One page, four pages
  with mixed sizes and `/Rotate` values of 0/90/180/270, and encrypted
  payloads: **0 differing subpixels** in every case
- extracted text, page count, page dimensions and rotations identical;
  every page content stream byte-identical; the carrier name never
  appears before a `Do` operator
- **by contrast**, the same check on a real-image carrier shows 783
  differing subpixels — only the synthetic channel is truly invisible
- **anchoring**: `/PieceInfo /STGO /Private` points at the carrier and
  carries `/LastModified`; both references present; **strip the
  `/Resources` entry and it survives, strip the `/PieceInfo` entry and
  it survives, strip both and the reader reports the payload gone**;
  removal leaves no `/XObject` or `/PieceInfo` behind, and another
  application's `/PieceInfo` entry is added alongside and left intact
- survives pikepdf save+reopen (x3) and a rewrite into object streams
- sizing: scales with the payload, a 14-byte message costs +807 bytes,
  20 KB round-trips, filling the carrier exactly works and one byte more
  grows it, the 2048x2048 ceiling is refused
- **capacity fallback**: one byte past a lossless carrier, one byte past
  a JPEG carrier (which is left byte-identical), and a sealed payload
  past a JPEG all move to a synthetic carrier; a PDF whose only image is
  a 16x16 logo takes a 5,000-byte payload with the logo untouched
- repeated embedding replaces and never stacks (4 embeds, 1 carrier
  each time); a real image takes over and the stale carrier is dropped
- corruption, wrong password, missing password, legacy pre-envelope
  payloads, 12 clean text-only documents producing no false positive,
  signed and encrypted text-only documents refused, reproducible output

**Real documents.** All **57** PDFs in the author's Downloads folder,
read in place and never modified:

| | |
|---|---|
| have a usable real image | 27 — **all 27 round-tripped**, plain and password-sealed (19 lossless, 8 JPEG) |
| **text-only (the new path)** | 29 — **all 29 round-tripped**, plain and password-sealed |
| password-protected | 1, refused cleanly |
| failures, or wrong answers | **0** |

One of those 27 only passes because of the capacity fallback: its single
66x53 JPEG holds 69 bytes, which takes the 33-byte test message but not
the same message sealed (77 bytes with AES overhead). It now falls back
to a synthetic carrier, and the page still renders identically.

For the 29 text-only documents, **every page was rendered by both
engines before and after — 166 pages each, zero differences** — and
extracted text and page geometry were identical in all 29. File growth
was -1,027 to +34,573 bytes, median **+905**; the extremes come from
qpdf rewriting the whole file, not from the carrier.

## Honest limits — read this before claiming support

- **A text-only PDF is now usable, but by a weaker channel.** The
  payload does not go into the text — it goes into an image that is
  added to the file and never drawn. Nothing on the page changes, and
  that is tested hard (two renderers, every page, 166 real pages).
  `/PieceInfo` makes the carrier owned rather than orphaned, so it is no
  longer the first thing a cleanup pass takes — but it is still an
  object the document does not *use*, and the `/STGO` markers make it
  obvious to anyone who opens the file structure. Do not describe this
  as "PDF steganography that works on any document".
- **There is still no PDF *text* channel**, and the two candidates
  remain a dead end and an unproven one — see below. The synthetic
  carrier sidesteps the problem rather than solving it.

### Why there is still no PDF text channel

**Invisible characters (what Word uses) do not port.** PDF stores glyph
codes into subsetted embedded fonts rather than Unicode. U+2060/U+FEFF
usually have no glyph in the subset, so they render as visible `□`
boxes. 14 of 36 text-only PDFs measured here use subset-embedded fonts.
This approach is rejected, not deferred.

**Kerning-nudge is EXPERIMENTAL and unproven — not a solution.** The
idea is to hide bits in the numeric kerning adjustments inside `TJ`
arrays. It is **not implemented here**, and a measurement over the 36
text-only PDFs in the corpus is the reason:

| | |
|---|---|
| files with **zero** kerning slots | **26 of 36 (72%)** |
| files with any slots | 10 of 36 |
| capacity: min / median / max | **0 / 0 / 766 bytes** |

Most PDF generators emit `Tj`, or `TJ` arrays with no kerning numbers at
all, so for nearly three-quarters of real text-only PDFs the channel has
**no capacity whatsoever**. Beyond capacity, it would have to survive:
rewriting and recompressing every content stream (a much larger edit
than swapping one image object), Type3 and CID-keyed fonts, text split
across form XObjects, and the fact that perturbing glyph advances moves
ink on the page rather than only changing bytes.

Treat it as a research direction with measured-poor odds, not as the
planned fix. For a text-only PDF today the synthetic carrier is what
there is; if you need the payload to survive an optimiser, add a real
picture to the document instead.
- **This hides data; it does not encrypt it.** The envelope's magic
  number makes a payload easier to find, not harder. The synthetic
  channel goes further and marks itself on purpose: reliable extraction
  was worth more than deniability that the unpainted image would not
  have provided anyway.
- LSB replacement in DCT coefficients is detectable by standard
  steganalysis (chi-square and histogram attacks).
- A progressive JPEG carrier is re-emitted as baseline. Pixels and
  payload are unaffected and baseline is what the PDF spec expects, but
  the file changes size.
- JPEG capacity is much smaller than lossless capacity — most
  coefficients are zero and are skipped. A 320x240 JPEG held 454 bytes
  where a same-sized lossless image would hold ~57,000.
- Legacy (pre-envelope) payloads are still read, and those have no
  checksum.
