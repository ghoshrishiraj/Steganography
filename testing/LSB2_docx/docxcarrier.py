"""Inspect a .docx: is it safe to touch, and what can carry a payload?

A DOCX is a ZIP of OOXML parts. This module answers three questions the
earlier prototype guessed at:

  1. Should we touch this file at all? Password-protected, digitally
     signed and edit-enforced documents are rejected, not silently
     rewritten (rewriting a signed document invalidates the signature).
  2. Which pictures can actually carry a payload? Every PNG in the
     package is inspected via its IHDR — not just the first one under
     word/media/, and not via cv2, which hides the colour model.
  3. Which one should we use? The smallest picture with enough room, so
     the rewritten part stays as small as possible.

Accepted carriers: 8-bit PNG, colour type 0 (greyscale), 2 (truecolour)
or 6 (truecolour+alpha). Palette, 16-bit and greyscale+alpha PNGs are
skipped — re-encoding them would change the colour model or the file
size far more than a payload should. In an RGBA picture only the colour
channels are used; alpha is preserved exactly.
"""

import io
import os
import re
import sys
import zipfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
if TESTING not in sys.path:
    sys.path.insert(0, TESTING)

from common import envelope, lsbbytes, pngtools          # noqa: E402
from common.envelope import StegoError                   # noqa: E402

OLE_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'          # encrypted OOXML
USABLE_COLOR_TYPES = (0, 2, 6)
PROTECTION = re.compile(rb'<w:documentProtection\b[^>]*w:enforcement="(1|true|on)"')


class DocxCarrier:
    """One usable picture inside the package."""

    def __init__(self, name, width, height, color, channels, capacity):
        self.name, self.color = name, color
        self.w, self.h = width, height
        self.channels = channels
        self.capacity = capacity

    @property
    def pixels(self):
        return self.w * self.h

    def __repr__(self):
        return (f'<{self.name} {self.w}x{self.h} {self.color} '
                f'cap={self.capacity}B>')


def guard(data):
    """Raise if this file must not be rewritten. Returns the ZIP on success."""
    if data[:8] == OLE_MAGIC:
        raise StegoError('this document is password-protected (encrypted '
                         'OOXML) — open it in Word, remove the password and '
                         'try again')
    if data[:2] != b'PK':
        raise StegoError('that is not a .docx file')
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise StegoError('this .docx is corrupt — it is not a readable ZIP')
    names = z.namelist()

    if any(n.startswith('_xmlsignatures/') for n in names):
        raise StegoError('this document is digitally signed — embedding would '
                         'break the signature, so it is refused')
    if '[Content_Types].xml' in names:
        if b'digital-signature' in z.read('[Content_Types].xml'):
            raise StegoError('this document carries a digital signature — '
                             'embedding would break it, so it is refused')
    if 'word/document.xml' not in names:
        raise StegoError('this ZIP is not a Word document (no '
                         'word/document.xml) — .xlsx/.pptx are not supported')
    if 'word/settings.xml' in names:
        if PROTECTION.search(z.read('word/settings.xml')):
            raise StegoError('this document has enforced editing protection — '
                             'remove it in Word (Review > Restrict Editing) '
                             'before embedding')
    return z


def _decode(data):
    """(pixels, payload view) for a usable PNG, or (None, None)."""
    try:
        meta = pngtools.info(data)
    except ValueError:
        return None, None
    if meta['depth'] != 8 or meta['color_type'] not in USABLE_COLOR_TYPES:
        return None, None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.shape[0] != meta['height'] or img.shape[1] != meta['width']:
        return None, None
    if img.dtype != np.uint8:
        return None, None
    # Alpha never carries payload: it stays byte-identical.
    view = img[:, :, :3] if img.ndim == 3 and img.shape[2] == 4 else img
    if img.ndim == 3 and img.shape[2] not in (3, 4):
        return None, None
    return img, view


def carriers(data):
    """Every usable picture, smallest first."""
    z = guard(data)
    out = []
    for name in z.namelist():
        if not name.lower().endswith('.png'):
            continue
        img, view = _decode(z.read(name))
        if img is None:
            continue
        room = lsbbytes.capacity(view) - envelope.OVERHEAD
        meta = pngtools.info(z.read(name))
        out.append(DocxCarrier(name, meta['width'], meta['height'],
                               meta['color'], view.size, max(0, room)))
    return sorted(out, key=lambda c: c.pixels)


def pick(data, need_bytes):
    """Smallest picture with room for `need_bytes`, or None if none fits."""
    for c in carriers(data):
        if c.capacity >= need_bytes:
            return c
    return None


def read_pixels(data, name):
    """(full image, payload view) for one named part."""
    z = guard(data)
    img, view = _decode(z.read(name))
    if img is None:
        raise StegoError(f'{name}: not a usable 8-bit PNG')
    return img, view


def encode_png(original, img):
    """Re-encode `img` as a PNG that keeps `original`'s sizing/colour chunks."""
    ok, buf = cv2.imencode('.png', img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    if not ok:
        raise StegoError('could not re-encode the carrier PNG')
    return pngtools.reencode_like(original, buf.tobytes())


def carrier_image(data):
    """First usable picture as BGR, for previews. None when there is none."""
    found = carriers(data)
    if not found:
        return None
    img, _ = read_pixels(data, found[0].name)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img[:, :, :3]
