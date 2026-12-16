"""Build sample.pdf from scratch (stdlib zlib only — no PDF library).

The PDF displays a heading, two lines of text, and one picture. The
picture is stored as a raw RGB Image XObject with /Filter /FlateDecode —
zlib is LOSSLESS, so the pixels survive byte-exact and can carry an LSB
payload. build_pdf()/extract_image() are shared with the sibling
encryption/decryption scripts.

Run from anywhere:  python testing\\LSB2_pdf\\make_sample.py
Reads  ../LSB2_image/cover.png
Writes sample.pdf   (this folder)
"""

import os
import re
import zlib

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
COVER = os.path.normpath(os.path.join(HERE, '..', 'LSB2_image', 'cover.png'))


def build_pdf(pixels):
    """pixels: HxWx3 uint8, RGB order. Returns the complete PDF bytes."""
    h, w = pixels.shape[:2]
    img_data = zlib.compress(pixels.tobytes())
    content = (
        b'BT /F1 18 Tf 72 720 Td (Steganography sample document) Tj ET\n'
        b'BT /F1 11 Tf 72 694 Td (This PDF carries an ordinary-looking picture below. The picture is the) Tj ET\n'
        b'BT /F1 11 Tf 72 679 Td (steganographic carrier: its 2 LSBs per channel can hold a hidden payload.) Tj ET\n'
        b'q 400 0 0 400 106 240 cm /Im1 Do Q\n'
    )
    objects = [
        (b'<< /Type /Catalog /Pages 2 0 R >>', None),
        (b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>', None),
        (b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] '
         b'/Resources << /XObject << /Im1 5 0 R >> '
         b'/Font << /F1 6 0 R >> >> /Contents 4 0 R >>', None),
        (b'<< /Length %d >>' % len(content), content),
        (b'<< /Type /XObject /Subtype /Image /Width %d /Height %d '
         b'/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode '
         b'/Length %d >>' % (w, h, len(img_data)), img_data),
        (b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>', None),
    ]

    out = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for i, (dct, stream) in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % i + dct + b'\n'
        if stream is not None:
            out += b'stream\n' + stream + b'\nendstream\n'
        out += b'endobj\n'

    xref_pos = len(out)
    out += b'xref\n0 %d\n' % (len(objects) + 1)
    out += b'0000000000 65535 f \n'
    for off in offsets:
        out += b'%010d 00000 n \n' % off
    out += (b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'
            % (len(objects) + 1, xref_pos))
    return bytes(out)


def extract_image(pdf_bytes):
    """Find the Flate image XObject and return its pixels (HxWx3 uint8, RGB)."""
    m = re.search(rb'<<[^>]*?/Subtype /Image[^>]*?>>', pdf_bytes)
    if m is None:
        raise SystemExit('no image XObject found — not a carrier PDF')
    dct = m.group(0)
    w = int(re.search(rb'/Width (\d+)', dct).group(1))
    h = int(re.search(rb'/Height (\d+)', dct).group(1))
    length = int(re.search(rb'/Length (\d+)', dct).group(1))
    start = pdf_bytes.index(b'stream\n', m.end()) + len(b'stream\n')
    raw = zlib.decompress(pdf_bytes[start:start + length])
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).copy()


def main():
    cover = cv2.imread(COVER)
    if cover is None:
        raise SystemExit(f'{COVER} not found')
    pixels = cv2.cvtColor(cover, cv2.COLOR_BGR2RGB)
    pdf = build_pdf(pixels)
    out = os.path.join(HERE, 'sample.pdf')
    with open(out, 'wb') as f:
        f.write(pdf)
    print(f'wrote sample.pdf ({len(pdf)} bytes) with a {pixels.shape[1]}x'
          f'{pixels.shape[0]} lossless (FlateDecode) carrier image')


if __name__ == '__main__':
    main()
