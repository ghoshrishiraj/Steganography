"""Hide a UTF-8 text inside a Word document -> embed.docx.

The .docx is only the envelope: a DOCX is a ZIP of OOXML parts. The
channel is chosen from what the document actually contains.

  1. Every PNG in the package is inspected. The SMALLEST one with enough
     room carries the payload in the 2 LSBs of its colour channels, so
     the rewritten part stays as small as possible. Alpha is untouched
     and the picture's sizing/colour chunks are carried across.
  2. Only if no picture fits does it fall back to the text layer —
     invisible characters woven between letters. That channel is
     fragile; see textlayer.py.

Every other part of the package is copied byte-for-byte, with the source
entry metadata reused so timestamps do not betray the rewrite.

Password-protected, digitally signed and edit-enforced documents are
refused rather than silently rewritten.

Passing a password additionally seals the payload with AES-256-GCM, so
the carrier hides the message and the cipher protects it.

Run from anywhere:  python testing\\LSB2_docx\\encryption.py ["text"] [password]
Reads  sample.docx    (this folder; run make_sample.py first)
Writes embed.docx     (this folder)
"""

import io
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
# Both, so the module works whether it is run as a script or loaded by
# file path (StegoUI does the latter, and then neither is on sys.path).
for _p in (TESTING, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import docxcarrier                                       # noqa: E402
import textlayer                                         # noqa: E402
from common import envelope, lsbbytes                    # noqa: E402
from common.envelope import StegoError                   # noqa: E402

DEFAULT_TEXT = 'Good Afternoon'
DOCUMENT = 'word/document.xml'


def capacities(data):
    """What this document could carry, per channel."""
    pics = docxcarrier.carriers(data)
    z = docxcarrier.guard(data)
    xml = z.read(DOCUMENT).decode('utf-8')
    text_room = max(0, textlayer.capacity(xml) - envelope.OVERHEAD)
    return {'pictures': pics,
            'picture_best': max((c.capacity for c in pics), default=0),
            'text_layer': text_room}


def choose(data, need):
    """(kind, carrier) for a payload of `need` bytes."""
    room = capacities(data)
    pic = next((c for c in room['pictures'] if c.capacity >= need), None)
    if pic is not None:
        return 'picture', pic
    if room['text_layer'] >= need:
        return 'text', None
    raise StegoError(
        f'text too long for this document: {need} bytes needed, but its '
        f'largest usable picture holds {room["picture_best"]} bytes and its '
        f'text layer holds {room["text_layer"]} bytes — shorten the text, or '
        f'add a larger PNG to the document')


def embed_docx(src, dst, text, password=None):
    """Hide `text`. Returns a description of the channel used.

    With a password the payload is sealed with AES-256-GCM before it is
    hidden, which costs 44 bytes of capacity. Capacity arithmetic needs no
    special case: `need` is derived from the finished blob either way.
    """
    data = src.read() if hasattr(src, 'read') else open(src, 'rb').read()
    blob = envelope.pack(text, password)
    need = len(blob) - envelope.OVERHEAD
    kind, carrier = choose(data, need)

    target = carrier.name if kind == 'picture' else DOCUMENT
    with zipfile.ZipFile(io.BytesIO(data)) as zin, \
            zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zout:
        for name in zin.namelist():
            # Reuse the source entry metadata: keeps timestamps identical to
            # the original (no rewrite trace) and the output reproducible.
            info = zin.getinfo(name)
            payload = zin.read(name)
            if name == target and kind == 'picture':
                img, view = docxcarrier.read_pixels(data, name)
                stego = lsbbytes.embed(view, blob)
                if img.ndim == 3 and img.shape[2] == 4:
                    img = img.copy()
                    img[:, :, :3] = stego               # alpha stays exact
                else:
                    img = stego
                payload = docxcarrier.encode_png(payload, img)
            elif name == target:
                xml = payload.decode('utf-8')
                payload = textlayer.embed(xml, blob).encode('utf-8')
            zout.writestr(info, payload)

    return (f'the picture {carrier.name}' if kind == 'picture'
            else 'invisible characters in the document text')


def embed_bytes(docx_bytes, text, password=None):
    """DOCX bytes in -> (DOCX bytes out, description of the channel used)."""
    dst = io.BytesIO()
    channel = embed_docx(io.BytesIO(docx_bytes), dst, text, password)
    return dst.getvalue(), channel


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_TEXT
    password = sys.argv[2] if len(sys.argv) > 2 else None
    src = os.path.join(HERE, 'sample.docx')
    if not os.path.exists(src):
        raise SystemExit('sample.docx not found — run make_sample.py first')

    with open(src, 'rb') as f:
        data = f.read()
    room = capacities(data)
    print(f'{len(room["pictures"])} usable picture(s); best holds '
          f'{room["picture_best"]} bytes, text layer holds '
          f'{room["text_layer"]} bytes')

    out, channel = embed_bytes(data, text, password)
    with open(os.path.join(HERE, 'embed.docx'), 'wb') as f:
        f.write(out)

    n = len(text.encode('utf-8'))
    sealed = ' [AES-256-GCM]' if password else ''
    print(f'embedded {n} bytes ("{text}"){sealed} into {channel} -> embed.docx '
          f'({len(out)} bytes, source {len(data)})')
    if 'picture' in channel:
        print('note: do not re-save from Word — "compress pictures" destroys '
              'the payload')
    else:
        print('note: the text layer is fragile — retyping the text or pasting '
              'it as plain text destroys the payload')


if __name__ == '__main__':
    main()
