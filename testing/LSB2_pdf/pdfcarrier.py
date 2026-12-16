"""Find and rewrite a carrier image inside a PDF — via pikepdf/qpdf.

This replaces an earlier regex-based rewriter. Parsing PDF with regular
expressions worked on simple files and quietly failed on real ones: it
could not follow an indirect /Length, could not read objects packed into
object streams, and rebuilt the cross-reference table by hand, which is
only correct for classic xref tables. pikepdf hands all of that to qpdf.

What this module accepts as a carrier
-------------------------------------
8-bit RGB image XObjects — /DeviceRGB, /CalRGB, or /ICCBased with /N 3:

  flate  losslessly compressed (Flate/LZW/RunLength). qpdf decodes it,
         including any predictor, so the payload goes in the 2 LSBs of
         the real samples. Lowest distortion; always preferred.
  jpeg   /DCTDecode. Embedded in the DCT coefficients and re-emitted as
         a JPEG (see common/jpegdct.py), so the object stays compressed
         instead of ballooning into a raw Flate stream the way the
         earlier version made it.

Skipped: image masks and /SMask /Mask targets (changing them would alter
transparency), greyscale and CMYK, 1/2/4/16-bit, JPX, CCITT and JBIG2,
and JPEGs with a chained filter.

When a document has none of the above — most real PDFs are text only —
or has some but none with room for the payload, synthetic.py adds a
carrier image that is never painted. Real images are always preferred:
they are already in the file, so using one leaves nothing new to find.
See synthetic.py for what that channel costs.

What changes in the file
------------------------
Only the chosen image object's data is rewritten. Every other object
keeps its contents, but the FILE is rewritten by qpdf, so byte offsets,
stream compression and the cross-reference layout are regenerated. The
output is not a byte-for-byte superset of the input — an incremental
update would be needed for that, and it is not what this does.

Refused outright: encrypted PDFs and digitally signed PDFs.
"""

import io
import os
import sys
import zlib

import cv2
import numpy as np
import pikepdf

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
for _p in (TESTING, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synthetic                                          # noqa: E402
from common import envelope, jpegdct, lsbbytes            # noqa: E402
from common.envelope import StegoError                    # noqa: E402

LOSSLESS_FILTERS = {'/FlateDecode', '/LZWDecode', '/RunLengthDecode'}
RGB_SPACES = {'/DeviceRGB', '/CalRGB'}


class NoRoom(StegoError):
    """This PDF cannot carry this payload in the images it already has.

    Caught by encryption.embed_bytes, which then synthesises a carrier.
    Both reasons are the same situation from the payload's point of
    view — there is nowhere to put it — so both are handled the same
    way. They stay distinct types because `pick()` is also called on its
    own, where the difference is worth reporting.
    """


class NoUsableImage(NoRoom):
    """The document has no image that could carry a payload at all."""


class InsufficientCapacity(NoRoom):
    """There are usable images, but none is big enough for this payload."""


class Carrier:
    """One usable image XObject, identified by object number."""

    def __init__(self, objgen, width, height, kind, capacity, filters=(),
                 synthetic=False):
        self.objgen = objgen
        self.num = objgen[0]
        self.w, self.h = width, height
        self.kind = kind
        self.capacity = capacity
        self.filters = tuple(filters)       # how the original was encoded
        self.synthetic = synthetic          # added by us, never painted

    @property
    def pixels(self):
        return self.w * self.h

    @property
    def channels(self):                       # kept for older callers
        return self.w * self.h * 3

    @property
    def channel(self):
        """How to describe where the payload lives, in one phrase."""
        if self.synthetic:
            return f'an unpainted {self.w}x{self.h} carrier image'
        how = 'JPEG' if self.kind == 'jpeg' else 'lossless'
        return f'a {self.w}x{self.h} {how} image in the document'

    def __repr__(self):
        return (f'<obj {self.num} {self.w}x{self.h} {self.kind}'
                f'{" synthetic" if self.synthetic else ""} '
                f'cap={self.capacity}B>')


def _open(data):
    try:
        pdf = pikepdf.open(io.BytesIO(data))
    except pikepdf.PasswordError:
        raise StegoError('this PDF is password-protected — unsupported')
    except Exception as e:
        raise StegoError(f'could not read this PDF ({type(e).__name__}: {e})')
    if pdf.is_encrypted:
        raise StegoError('this PDF is encrypted — remove the protection '
                         'before embedding')
    _refuse_if_signed(pdf)
    return pdf


def _refuse_if_signed(pdf):
    root = pdf.Root
    acro = root.get('/AcroForm')
    signed = False
    if acro is not None:
        try:
            signed = bool(int(acro.get('/SigFlags', 0)) & 1)
        except (TypeError, ValueError):
            signed = False
        for field in (acro.get('/Fields') or []):
            try:
                if str(field.get('/FT')) == '/Sig':
                    signed = True
            except Exception:
                continue
    if root.get('/Perms') is not None:
        signed = True                        # DocMDP / certification
    if signed:
        raise StegoError('this PDF is digitally signed — embedding would '
                         'invalidate the signature, so it is refused')


def _filters(obj):
    f = obj.get('/Filter')
    if f is None:
        return []
    if isinstance(f, pikepdf.Array):
        return [str(x) for x in f]
    return [str(f)]


def _is_rgb(obj):
    cs = obj.get('/ColorSpace')
    if cs is None:
        return False
    if str(cs) in RGB_SPACES:
        return True
    if isinstance(cs, pikepdf.Array) and len(cs) == 2:
        head = str(cs[0])
        if head == '/ICCBased':
            try:
                return int(cs[1].get('/N', 0)) == 3
            except Exception:
                return False
        if head == '/CalRGB':
            return True
    return False


def _masks(pdf):
    """Objects used as transparency masks — never safe to use as carriers."""
    out = set()
    for obj in pdf.objects:
        if not isinstance(obj, pikepdf.Stream):
            continue
        for key in ('/SMask', '/Mask'):
            try:
                m = obj.get(key)
            except Exception:
                continue
            if isinstance(m, pikepdf.Stream):
                try:
                    out.add(m.objgen)
                except Exception:
                    pass
    return out


def _classify(obj, masks):
    """(kind, w, h) for a usable image, or None."""
    try:
        if obj.get('/Subtype') != pikepdf.Name('/Image'):
            return None
        if obj.objgen in masks or bool(obj.get('/ImageMask', False)):
            return None
        if int(obj.get('/BitsPerComponent', 0)) != 8 or not _is_rgb(obj):
            return None
        w, h = int(obj.get('/Width', 0)), int(obj.get('/Height', 0))
    except Exception:
        return None
    if w <= 0 or h <= 0:
        return None

    filters = _filters(obj)
    if filters == ['/DCTDecode']:
        return 'jpeg', w, h
    if filters and all(f in LOSSLESS_FILTERS for f in filters):
        return 'flate', w, h
    if not filters:
        return 'flate', w, h
    return None


def _capacity(obj, kind, w, h):
    """Payload bytes this image can hold, envelope overhead already removed."""
    try:
        if kind == 'flate':
            data = obj.read_bytes()
            if len(data) != w * h * 3:
                return None               # not plain interleaved RGB samples
            room = lsbbytes.capacity(np.frombuffer(data, np.uint8))
        else:
            room = jpegdct.capacity(obj.read_raw_bytes())
    except StegoError:
        return None
    except Exception:
        return None
    return max(0, room - envelope.OVERHEAD)


def carriers(data):
    """Every usable image, smallest first. Capacity is computed for real."""
    pdf = _open(data)
    masks = _masks(pdf)
    found = []
    for obj in pdf.objects:
        if not isinstance(obj, pikepdf.Stream):
            continue
        what = _classify(obj, masks)
        if what is None:
            continue
        kind, w, h = what
        room = _capacity(obj, kind, w, h)
        if room is None:
            continue
        found.append(Carrier(obj.objgen, w, h, kind, room, _filters(obj),
                             synthetic=synthetic.is_marked(obj)))
    return sorted(found, key=lambda c: (c.pixels, c.num))


def pick(data, need_bytes=0, allow_synthetic=False):
    """Smallest image with room for `need_bytes`; lossless ones first.

    Lossless carriers are preferred because spatial LSB perturbs a single
    sample by at most 3, while a DCT edit spreads over an 8x8 block.

    Carriers we added ourselves are excluded by default. Embedding into
    one would mean writing into an image sized for the *previous*
    payload; embed_synthetic replaces it at the right size instead.
    Readers pass allow_synthetic=True, since by then it is just an image
    with something in it.
    """
    cands = [c for c in carriers(data) if allow_synthetic or not c.synthetic]
    if not cands:
        raise NoUsableImage(
            'no usable image in this PDF — it needs an 8-bit RGB picture '
            '(JPEG is fine). Greyscale/CMYK scans, JPEG 2000 and image masks '
            'cannot carry a payload, and a text-only PDF has nothing to hide '
            'a payload in')
    for kind in ('flate', 'jpeg'):
        for c in cands:
            if c.kind == kind and c.capacity >= need_bytes:
                return c
    best = max(cands, key=lambda c: c.capacity)
    raise InsufficientCapacity(
        f'text too long for this PDF: {need_bytes} bytes needed, but its '
        f'roomiest usable image ({best.w}x{best.h}, {best.kind}) holds '
        f'{best.capacity} bytes')


def _resolve(pdf, carrier):
    obj = pdf.get_object(carrier.objgen[0], carrier.objgen[1])
    if not isinstance(obj, pikepdf.Stream):
        raise StegoError(f'object {carrier.num} is no longer an image stream')
    return obj


def _save(pdf):
    # compress_streams=False on purpose. qpdf's default deflates every
    # stream it can, which on a file that stored its images uncompressed
    # cut 7.5 MB down to 154 KB — nothing was lost, but a 98% size drop is
    # about the loudest tell a steganographic tool could leave. Leaving it
    # off keeps every untouched stream exactly as its producer wrote it;
    # the carrier is compressed explicitly in embed_blob instead.
    buf = io.BytesIO()
    pdf.save(buf, compress_streams=False, linearize=False,
             object_stream_mode=pikepdf.ObjectStreamMode.preserve)
    return buf.getvalue()


def read_pixels(data, carrier):
    """Carrier pixels as HxWx3 uint8, RGB order — for previews and checks."""
    pdf = _open(data)
    obj = _resolve(pdf, carrier)
    if carrier.kind == 'flate':
        raw = obj.read_bytes()
        if len(raw) != carrier.w * carrier.h * 3:
            raise StegoError('carrier image is not plain 8-bit RGB samples')
        return np.frombuffer(raw, np.uint8).reshape(carrier.h, carrier.w, 3).copy()
    img = cv2.imdecode(np.frombuffer(obj.read_raw_bytes(), np.uint8),
                       cv2.IMREAD_COLOR)
    if img is None or img.shape[:2] != (carrier.h, carrier.w):
        raise StegoError('could not decode the JPEG carrier image')
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def embed_blob(data, carrier, blob):
    """Return the PDF with `blob` hidden in `carrier`."""
    pdf = _open(data)
    # A file carries one payload. If an earlier embed had to synthesise a
    # carrier and this one has a real image to use, the old carrier has to
    # go — otherwise the file holds two payloads and the reader picks
    # whichever it reaches first.
    synthetic.purge(pdf)
    obj = _resolve(pdf, carrier)
    if carrier.kind == 'flate':
        raw = obj.read_bytes()
        if len(raw) != carrier.w * carrier.h * 3:
            raise StegoError('carrier image is not plain 8-bit RGB samples')
        stego = lsbbytes.embed(np.frombuffer(raw, np.uint8), blob).tobytes()
        if '/DecodeParms' in obj:
            del obj['/DecodeParms']       # predictor already undone by qpdf
        # Re-encode the way the original was encoded, so this object's size
        # barely moves. LZW/RunLength become Flate — we cannot emit those,
        # and Flate is the closest lossless equivalent.
        if carrier.filters:
            obj.write(zlib.compress(stego, 9), filter=pikepdf.Name('/FlateDecode'))
        else:
            obj.write(stego)              # it was stored raw; keep it raw
    else:
        stego = jpegdct.embed(obj.read_raw_bytes(), blob)
        if '/DecodeParms' in obj:
            del obj['/DecodeParms']
        obj.write(stego, filter=pikepdf.Name('/DCTDecode'))
    return _save(pdf)


def extract_blob(data, carrier):
    """Recover the raw blob from `carrier`. Raises StegoError when absent."""
    pdf = _open(data)
    obj = _resolve(pdf, carrier)
    if carrier.kind == 'flate':
        raw = obj.read_bytes()
        if len(raw) != carrier.w * carrier.h * 3:
            raise StegoError('carrier image is not plain 8-bit RGB samples')
        return lsbbytes.extract(np.frombuffer(raw, np.uint8))
    return jpegdct.extract(obj.read_raw_bytes())


def embed_synthetic(data, blob):
    """Add an unpainted carrier image sized for `blob`, and hide it there.

    Returns (PDF bytes, Carrier). Unlike embed_blob's caller, the Carrier
    describes the *output* file: object numbers are assigned by qpdf when
    it writes, so the only honest way to name the object is to look for
    it in the finished bytes.
    """
    pdf = _open(data)
    synthetic.purge(pdf)                     # replace, never accumulate
    w, h = synthetic.dimensions(len(blob))
    stego = lsbbytes.embed(synthetic.base_pixels(w, h).reshape(-1),
                           blob).tobytes()
    synthetic.attach(pdf, stego, w, h)
    out = _save(pdf)

    for c in carriers(out):
        if c.synthetic:
            return out, c
    raise StegoError('internal error: the carrier image did not survive the '
                     'save — please report this file')


# ---- compatibility helpers ------------------------------------------------

def find_carrier(data):
    return pick(data, 0, allow_synthetic=True)


def extract_image(data):
    """Pixels of the most likely payload carrier (lossless first)."""
    return read_pixels(data, pick(data, 0, allow_synthetic=True))
