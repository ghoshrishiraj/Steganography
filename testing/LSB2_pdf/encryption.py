"""Hide a UTF-8 text inside an image carried by a PDF -> embed.pdf.

The PDF is only the envelope. The smallest image with enough room is
picked and rewritten in place; lossless images are preferred because a
spatial LSB edit moves a sample by at most 3, while a JPEG carrier is
edited in the DCT domain and a change there spreads over an 8x8 block.
Either way the image keeps its compression: a JPEG stays a JPEG.

A document with nowhere to put the payload — no usable image at all,
which most real PDFs are, or images too small to hold it — gets a
carrier added, sized to the payload and never painted on any page. See
synthetic.py: it is a weaker channel, easy for an inspector to spot and
lost by anything that rebuilds the document, so a real image is always
used when one has room.

The file itself is rewritten by qpdf, so object contents survive but
byte offsets and the cross-reference layout are regenerated. Encrypted
and digitally signed PDFs are refused.

Run from anywhere:  python testing\\LSB2_pdf\\encryption.py ["your text"]
Reads  sample.pdf    (this folder; run make_sample.py first)
Writes embed.pdf     (this folder)
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
for _p in (TESTING, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pdfcarrier as pdfc                                 # noqa: E402
from common import envelope                               # noqa: E402

DEFAULT_TEXT = 'Good Afternoon'


def embed_bytes(pdf_bytes, text, password=None):
    """PDF bytes in -> (PDF bytes out, carrier used).

    With a password the payload is sealed with AES-256-GCM first, costing
    44 bytes of capacity; `need` comes from the finished blob either way.
    """
    blob = envelope.pack(text, password)
    need = len(blob) - envelope.OVERHEAD
    try:
        carrier = pdfc.pick(pdf_bytes, need)
    except pdfc.NoRoom:
        # No image at all, or none with room for this payload. Both mean
        # the same thing here: there is nowhere to put it, so make one.
        return pdfc.embed_synthetic(pdf_bytes, blob)
    return pdfc.embed_blob(pdf_bytes, carrier, blob), carrier


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TEXT
    password = sys.argv[2] if len(sys.argv) > 2 else None
    src = os.path.join(HERE, 'sample.pdf')
    if not os.path.exists(src):
        raise SystemExit('sample.pdf not found — run make_sample.py first')

    with open(src, 'rb') as f:
        data = f.read()

    found = [c for c in pdfc.carriers(data) if not c.synthetic]
    print(f'{len(found)} usable image(s): ' +
          (', '.join(f'obj {c.num} {c.w}x{c.h} {c.kind} {c.capacity}B'
                     for c in found[:6]) + ('...' if len(found) > 6 else '')
           if found else 'none — a carrier image will be added'))

    out, carrier = embed_bytes(data, text, password)
    with open(os.path.join(HERE, 'embed.pdf'), 'wb') as f:
        f.write(out)

    n = len(text.encode('utf-8'))
    how = ('2 LSBs of its samples' if carrier.kind == 'flate'
           else 'its DCT coefficients (still a JPEG)')
    sealed = ' [AES-256-GCM]' if password else ''
    where = ('a new unpainted carrier image' if carrier.synthetic
             else f'image object {carrier.num}')
    print(f'embedded {n} bytes ("{text}"){sealed} into {where} '
          f'({carrier.w}x{carrier.h}, {carrier.kind}) via {how} -> embed.pdf '
          f'({len(out)} bytes, source {len(data)})')
    if carrier.synthetic:
        print('note: this PDF had no picture, so one was added and is never '
              'drawn on any page. The pages render exactly as before, but an '
              'optimizer that prunes unused objects will take the payload '
              'with it, and the carrier is plainly visible to anyone who '
              'inspects the file structure.')
    else:
        print('note: the payload dies if the image is recompressed — keep the '
              'PDF away from optimizers/converters ("reduce file size", '
              'print-to-PDF)')


if __name__ == '__main__':
    main()
