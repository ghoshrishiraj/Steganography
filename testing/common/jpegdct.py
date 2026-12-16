"""DCT-coefficient codec for baseline JPEG — keeps a JPEG a JPEG.

Spatial LSBs cannot survive JPEG: the quantiser throws them away. The
earlier prototype dodged that by decoding the JPEG and storing the pixels
back as a lossless Flate stream, which worked but replaced a compressed
object with a raw one — a large, obvious change to the file.

This module embeds in the quantised DCT coefficients instead, so the
carrier is re-emitted as a JPEG with its own quantisation tables intact.
Entropy coding is lossless, so the coefficients — and therefore the
payload — survive exactly.

Coefficient selection
---------------------
Payload bits go in the LSB of the *magnitude* of AC coefficients with
|c| >= 2, taken in plane order (Y, Cb, Cr), block-raster order, zig-zag
index 1..63.

That set is invariant under the edit: (|c| & ~1) | bit is still >= 2 for
any |c| >= 2, so the decoder reconstructs exactly the same list with no
side information. DC coefficients and coefficients in {-1, 0, 1} are
never touched — zeroes carry the bulk of JPEG's compression, and moving
one to +-1 would both bloat the file and show up in a histogram.

Honest costs
------------
- Capacity is far smaller than spatial LSB (hundreds of bytes for a small
  image, tens of KB for a large one) because most coefficients are zero.
- Visual impact is larger per bit: each changed coefficient perturbs a
  whole 8x8 block. Measured max pixel error ~20, mean well under 0.1 on a
  photograph at quality 90, but clearly worse on small or low-quality
  images.
- LSB replacement in DCT coefficients is detectable by standard
  steganalysis (chi-square / histogram attacks). It hides from a reader,
  not from an analyst.
- A progressive JPEG is re-emitted as baseline. Pixels and payload are
  unaffected, the file changes size, and baseline is what the PDF spec
  expects anyway.
"""

import os
import tempfile

import numpy as np

from .envelope import StegoError

try:
    import jpeglib
except ImportError:                                   # pragma: no cover
    jpeglib = None

HEADER_BITS = 32


def available():
    return jpeglib is not None


def _require():
    if jpeglib is None:
        raise StegoError('JPEG carriers need the "jpeglib" package '
                         '(pip install jpeglib)')


def _read(data):
    """Parse JPEG bytes into a jpeglib DCT object via a temp file."""
    _require()
    fd, path = tempfile.mkstemp(suffix='.jpg')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        try:
            d = jpeglib.read_dct(path)
            d.load()                                  # detach from the file
        except Exception as e:
            raise StegoError(f'could not read this JPEG ({type(e).__name__}) — '
                             f'arithmetic-coded, 12-bit and damaged JPEGs are '
                             f'not supported')
    finally:
        os.unlink(path)
    if getattr(d, 'has_black', False) or d.num_components not in (1, 3):
        raise StegoError(f'JPEG has {d.num_components} components '
                         f'(CMYK/YCCK) — only greyscale and YCbCr are supported')
    return d


def _write(d):
    fd, path = tempfile.mkstemp(suffix='.jpg')
    os.close(fd)
    try:
        d.write_dct(path)
        with open(path, 'rb') as f:
            return f.read()
    finally:
        os.unlink(path)


def _planes(d):
    return [p for p in (d.Y, d.Cb, d.Cr) if p is not None]


def _ac_view(plane):
    """(non-contiguous AC view, flat copy of it). Write back through the view."""
    ac = plane.reshape(-1, 64)[:, 1:]
    return ac, ac.reshape(-1)


def _slots(flat):
    return np.flatnonzero(np.abs(flat) >= 2)


def _bit_capacity(d):
    return int(sum(_slots(_ac_view(p)[1]).size for p in _planes(d)))


def capacity(jpeg_bytes):
    """Payload bytes this JPEG can carry, header already deducted."""
    return max(0, (_bit_capacity(_read(jpeg_bytes)) - HEADER_BITS) // 8)


def _bits_of(blob):
    return np.unpackbits(np.frombuffer(blob, dtype=np.uint8)).astype(np.int32)


def embed(jpeg_bytes, blob):
    """Return new JPEG bytes carrying `blob`."""
    d = _read(jpeg_bytes)
    if not blob:
        raise StegoError('empty payload — nothing to embed')
    length = np.array([(len(blob) >> s) & 1 for s in range(31, -1, -1)],
                      dtype=np.int32)
    bits = np.concatenate([length, _bits_of(blob)])

    room = _bit_capacity(d)
    if bits.size > room:
        raise StegoError(f'payload too long: {len(blob)} bytes > capacity '
                         f'{max(0, (room - HEADER_BITS) // 8)} bytes for this '
                         f'JPEG carrier')

    pos = 0
    for plane in _planes(d):
        if pos >= bits.size:
            break
        ac, flat = _ac_view(plane)
        where = _slots(flat)[:bits.size - pos]
        if where.size == 0:
            continue
        chunk = bits[pos:pos + where.size]
        mag = np.abs(flat[where])
        flat[where] = ((mag & ~1) | chunk) * np.sign(flat[where])
        ac[:] = flat.reshape(ac.shape)                # write back through view
        pos += where.size
    return _write(d)


def extract(jpeg_bytes):
    """Recover the blob embedded by `embed`."""
    d = _read(jpeg_bytes)
    total = _bit_capacity(d)
    if total < HEADER_BITS:
        raise StegoError('no hidden payload found in this JPEG')

    harvest, pos = [], 0
    for plane in _planes(d):
        ac, flat = _ac_view(plane)
        where = _slots(flat)
        harvest.append(np.abs(flat[where]) & 1)
        pos += where.size
    bits = np.concatenate(harvest).astype(np.uint8)

    n = 0
    for b in bits[:HEADER_BITS]:
        n = (n << 1) | int(b)
    room = (bits.size - HEADER_BITS) // 8
    if n == 0 or n > room:
        raise StegoError('no hidden payload found in this JPEG')
    body = bits[HEADER_BITS:HEADER_BITS + n * 8]
    return np.packbits(body).tobytes()
