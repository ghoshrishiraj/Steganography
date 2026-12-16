"""A carrier image for PDFs that contain no usable one.

Most real PDFs are text only. The image channel simply has nothing to
work with there, and measuring the alternatives did not produce a way
out: across 36 text-only files, kerning-nudge capacity was zero in 26 of
them, median 0 bytes. Rather than keep tuning a channel that is not
there, this module adds one.

What it does
------------
Builds a lossless 8-bit RGB /FlateDecode image XObject, sized to the
payload, and attaches it to the document *without ever painting it*.
The payload then rides in its samples through the ordinary LSB codec —
same envelope, same CRC, same optional AES-256-GCM. No page content
stream is touched, so nothing about the rendered page changes.

Where it is attached, and why twice
-----------------------------------
qpdf garbage-collects any object the document tree cannot reach, so the
image cannot simply be dropped into the file: it has to be referenced
from somewhere. An object that nothing points at is the first thing any
cleanup pass discards, so it is referenced from two places:

  1. the document catalog's /PieceInfo, as
     /PieceInfo /STGO << /LastModified ... /Private <image> >>.

     This is the anchor that matters. /PieceInfo is the mechanism the
     PDF specification provides for an application to keep its own
     private data in a file (ISO 32000-1 s14.5, "page-piece
     dictionaries"); Illustrator and InDesign use it for exactly this.
     It is defined as data a processor must not interpret and must not
     render, which makes it both safe and durable: a tool that
     preserves document structure preserves /PieceInfo, because
     throwing it away is how you destroy another application's
     round-trip data. The object is owned, not orphaned.

  2. the first page's /Resources /XObject dictionary, under a distinct
     name. The natural home for an image XObject, and a second path to
     the same object.

Reference (2) alone would not be enough: "remove unused resources"
walks the content streams, sees nothing paints /STGO0, deletes the
entry, and the object is collected on the next save. Reference (1)
alone is enough, and is what survives that. Keeping both means a
sanitiser that strips unknown /PieceInfo applications still leaves the
resource path intact. Neither reference is consulted during rendering;
both are tested independently, including with the other removed.

/LastModified is required in a page-piece data dictionary. It is a
fixed timestamp rather than the current time, because two embeds of the
same text have to produce identical bytes — a constant date is its own
small tell, and is the price of that.

How it is marked
----------------
The image stream dictionary carries a private key, /STGO 1. That makes
the channel unambiguous to the reader: it never has to guess whether an
image is a deliberate carrier or a picture whose low bits happen to
decode. The generic image scan still finds this image on its own, so a
tool that strips the private key does not cost you the payload — the
mark makes extraction *reliable*, it is not what makes it *possible*.

The obvious cost: /STGO in the catalog, /STGO0 in a Resources
dictionary and /STGO on the image are a signature. A file with no
visible pictures that nonetheless contains an unpainted RGB image is
already odd; the marker makes it plainly readable. This channel is
structurally detectable and is not trying not to be. It hides a message
from someone reading the document, not from someone inspecting it.

What removes it
---------------
Being owned by /PieceInfo rather than orphaned means ordinary saves,
rewrites and resource pruning leave it alone. What still takes it:
anything that rebuilds the document rather than editing it —
print-to-PDF, rasterising, converting through another format — and
sanitisers that deliberately strip private application data, which is a
thing some redaction tools do on purpose. "Reduce file size" varies by
implementation: dropping unused *resources* no longer costs the
payload, but a tool that also discards unknown /PieceInfo applications
will take it.
"""

import math
import zlib

import numpy as np
import pikepdf
from pikepdf import Dictionary, Name

from common import lsbbytes
from common.envelope import StegoError

MARK = '/STGO'                  # private key on the image stream dictionary
MARK_VERSION = 1
APP_NAME = '/STGO'              # our application's slot in /PieceInfo
RES_PREFIX = 'STGO'             # /STGO0, /STGO1, ... in /Resources /XObject
LAST_MODIFIED = 'D:20260101000000Z'        # fixed: output must be reproducible

# An earlier revision hung the carrier off a bare /STGO key in the catalog.
# Nothing shipped with it, but purge() still clears it so a file written by
# that revision is cleaned up rather than left with a second payload.
LEGACY_CATALOG_KEY = '/STGO'

MIN_SIDE = 16                   # below this the object dictionary dominates
SIDE_STEP = 8                   # quantises what the dimensions leak
MAX_SIDE = 2048                 # ~3 MB of payload; a sanity ceiling


# ------------------------------------------------------------------ sizing ---

def capacity_of(w, h):
    """Payload bytes an w*h RGB image can carry, before envelope overhead."""
    return max(0, (w * h * 3 - lsbbytes.PAYLOAD_START) // 4)


def dimensions(blob_len):
    """Smallest square that holds `blob_len` bytes of framed payload.

    Square and quantised to SIDE_STEP so the dimensions leak the payload
    length in steps rather than exactly — the envelope already leaks the
    length, but there is no reason to publish it twice.
    """
    if blob_len <= 0:
        raise StegoError('empty payload — nothing to embed')
    channels = lsbbytes.PAYLOAD_START + blob_len * 4
    pixels = -(-channels // 3)
    side = max(MIN_SIDE, math.isqrt(pixels - 1) + 1)
    side = -(-side // SIDE_STEP) * SIDE_STEP
    while side * side * 3 < channels:          # rounding can only help; be sure
        side += SIDE_STEP
    if side > MAX_SIDE:
        raise StegoError(f'payload needs a {side}x{side} carrier image, past '
                         f'the {MAX_SIDE}x{MAX_SIDE} ceiling — embed it in a '
                         f'PDF that already has a picture instead')
    return side, side


def base_pixels(w, h):
    """The image the payload is written into: a deterministic gradient.

    Deterministic because two embeds of the same text must produce the
    same bytes, and smooth because the tail past the payload then costs
    almost nothing once Flate has had it.
    """
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    fx = x / max(w - 1, 1)
    fy = y / max(h - 1, 1)
    img = np.stack([40 + 170 * fx,
                    40 + 170 * fy,
                    40 + 170 * (fx + fy) / 2], axis=-1)
    return np.clip(img, 0, 255).astype(np.uint8)


# ------------------------------------------------------------- recognition ---

def is_marked(obj):
    """True for an image this module created."""
    try:
        if not isinstance(obj, pikepdf.Stream):
            return False
        return obj.get(MARK) is not None
    except Exception:
        return False


def find(pdf):
    """Every marked carrier in the document.

    The returned streams belong to `pdf` and do not keep it alive. Hold a
    reference to it for as long as you read them: objects taken from a
    collected Pdf read back as empty rather than raising.
    """
    return [o for o in pdf.objects if is_marked(o)]


# -------------------------------------------------------------- attachment ---

def _own_resources(page):
    """The page's own /Resources, created from the inherited one if absent.

    /Resources is an inheritable attribute: a page may not carry its own
    and take the /Pages node's instead. Writing a fresh empty dictionary
    onto such a page would shadow the inherited one and strip the fonts
    off it, so the inherited contents are copied down first. The
    effective resources are identical either way, which is what keeps
    rendering unchanged.
    """
    res = page.obj.get('/Resources')
    if res is not None:
        return res
    inherited = None
    node = page.obj.get('/Parent')
    seen = 0
    while node is not None and seen < 64:      # /Parent chains can be cyclic
        got = node.get('/Resources')
        if got is not None:
            inherited = got
            break
        node = node.get('/Parent')
        seen += 1
    res = Dictionary(inherited) if inherited is not None else Dictionary()
    page.obj['/Resources'] = res
    return res


def _free_name(xobjects):
    taken = {str(k) for k in xobjects.keys()}
    i = 0
    while f'/{RES_PREFIX}{i}' in taken:
        i += 1
    return f'/{RES_PREFIX}{i}'


def _anchor(pdf, obj):
    """Own the image through the catalog's /PieceInfo (ISO 32000-1 s14.5)."""
    root = pdf.Root
    if '/PieceInfo' not in root:
        root['/PieceInfo'] = Dictionary()
    root['/PieceInfo'][APP_NAME] = Dictionary(
        LastModified=pikepdf.String(LAST_MODIFIED),
        Private=obj)


def attach(pdf, samples, w, h):
    """Add `samples` (raw interleaved RGB) as an unpainted carrier image."""
    st = pikepdf.Stream(pdf, b'')
    # Written pre-compressed with an explicit filter: pdfcarrier saves with
    # compress_streams=False, so qpdf will not deflate it for us.
    st.write(zlib.compress(samples, 9), filter=Name('/FlateDecode'))
    st.Type, st.Subtype = Name.XObject, Name.Image
    st.Width, st.Height = w, h
    st.ColorSpace, st.BitsPerComponent = Name.DeviceRGB, 8
    st[MARK] = MARK_VERSION
    obj = pdf.make_indirect(st)

    _anchor(pdf, obj)                          # the reference that owns it
    if len(pdf.pages) > 0:                     # and a second path to it
        res = _own_resources(pdf.pages[0])
        if '/XObject' not in res:
            res['/XObject'] = Dictionary()
        res['/XObject'][_free_name(res['/XObject'])] = obj
    return obj


def purge(pdf):
    """Drop every marked carrier, so an embed replaces rather than piles up.

    References are what keep an object alive; removing them is enough,
    qpdf collects the orphan on save. Returns the number of references
    removed.
    """
    removed = 0
    pieces = pdf.Root.get('/PieceInfo')
    if pieces is not None and APP_NAME in pieces:
        del pieces[APP_NAME]
        removed += 1
        if len(pieces) == 0:
            # A document that had no /PieceInfo should not be left with an
            # empty one; one that had its own keeps them.
            del pdf.Root['/PieceInfo']
    if LEGACY_CATALOG_KEY in pdf.Root:
        del pdf.Root[LEGACY_CATALOG_KEY]
        removed += 1
    for page in pdf.pages:
        res = page.obj.get('/Resources')
        if res is None:
            continue
        xobjects = res.get('/XObject')
        if xobjects is None:
            continue
        for name in [str(k) for k in xobjects.keys()]:
            try:
                target = xobjects[name]
            except Exception:
                continue
            if is_marked(target):
                del xobjects[name]
                removed += 1
        if len(xobjects) == 0:
            # Put the page back the shape we found it in: a text-only page
            # had no /XObject dictionary before we made one.
            del res['/XObject']
    return removed
