"""Prove a PDF still looks and reads exactly the same after embedding.

The synthetic carrier's whole claim is that it changes nothing a reader
sees. That is a claim about rendering, not about structure, so it is
checked by actually rendering: every page, both engines, compared pixel
for pixel.

Two independent engines, because they fail differently:

  PDFium  the renderer Chromium uses for PDFs — this is the same C++
          engine, driven through pypdfium2 rather than through a browser
          window, so the comparison is deterministic and there is no
          viewer chrome or zoom level in the picture.
  MuPDF   a separate implementation with its own parser and rasteriser,
          via PyMuPDF. If a change slipped past one engine's tolerance
          the other is unlikely to share the blind spot.

Also checked here, because "renders the same" is not the whole of
"unchanged": extracted text, page count, page geometry and /Rotate.

Test-only. Neither engine is imported by the pipeline itself.
"""

import numpy as np

try:
    import pypdfium2 as pdfium
except ImportError:                                        # pragma: no cover
    pdfium = None
try:
    import fitz                                            # PyMuPDF
except ImportError:                                        # pragma: no cover
    fitz = None

SCALE = 2.0                       # 144 dpi against PDF's 72 dpi default
DPI = 72 * SCALE


def available():
    """Which engines this machine can run. Missing ones are skipped loudly."""
    return {'pdfium': pdfium is not None, 'mupdf': fitz is not None}


def pdfium_pages(data):
    """Every page rasterised by Chromium's PDF engine, as HxWx3 uint8."""
    if pdfium is None:
        raise RuntimeError('pypdfium2 is not installed')
    doc = pdfium.PdfDocument(data)
    try:
        out = []
        for page in doc:
            bitmap = page.render(scale=SCALE)
            out.append(np.asarray(bitmap.to_numpy())[:, :, :3].copy())
        return out
    finally:
        doc.close()


def mupdf_pages(data):
    """Every page rasterised by MuPDF, as HxWx3 uint8."""
    if fitz is None:
        raise RuntimeError('PyMuPDF is not installed')
    doc = fitz.open(stream=data, filetype='pdf')
    try:
        out = []
        for page in doc:
            pix = page.get_pixmap(dpi=int(DPI))
            arr = np.frombuffer(pix.samples, np.uint8)
            out.append(arr.reshape(pix.height, pix.width, pix.n)[:, :, :3].copy())
        return out
    finally:
        doc.close()


def compare(before, after):
    """(ok, detail) for two lists of page rasters."""
    if len(before) != len(after):
        return False, f'page count {len(before)} -> {len(after)}'
    for i, (a, b) in enumerate(zip(before, after)):
        if a.shape != b.shape:
            return False, f'page {i + 1} raster {a.shape} -> {b.shape}'
        if not np.array_equal(a, b):
            diff = np.abs(a.astype(int) - b.astype(int))
            return False, (f'page {i + 1} differs: {int((diff > 0).sum())} '
                           f'subpixels, max {int(diff.max())}')
    px = sum(a.shape[0] * a.shape[1] for a in before)
    return True, f'{len(before)} page(s), {px:,} pixels each engine, 0 differ'


def renders_identically(before_bytes, after_bytes):
    """(ok, detail) — both engines, every page, exact equality."""
    notes = []
    for name, fn in (('pdfium', pdfium_pages), ('mupdf', mupdf_pages)):
        ok, detail = compare(fn(before_bytes), fn(after_bytes))
        if not ok:
            return False, f'{name}: {detail}'
        notes.append(f'{name} {detail}')
    return True, '; '.join(notes)


# ------------------------------------------------------------- non-visual ---

def geometry(data):
    """(width, height, rotation) per page, rounded — MediaBox after /Rotate."""
    if fitz is None:
        raise RuntimeError('PyMuPDF is not installed')
    doc = fitz.open(stream=data, filetype='pdf')
    try:
        return [(round(p.rect.width, 3), round(p.rect.height, 3), p.rotation)
                for p in doc]
    finally:
        doc.close()


def text(data):
    """Visible text per page, as a reader would select it."""
    if fitz is None:
        raise RuntimeError('PyMuPDF is not installed')
    doc = fitz.open(stream=data, filetype='pdf')
    try:
        return [p.get_text() for p in doc]
    finally:
        doc.close()
