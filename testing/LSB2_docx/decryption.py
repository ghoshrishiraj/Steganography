"""Recover the hidden text from embed.docx.

Search order matters. Every picture in the package is tried, then the
text layer — but in two passes:

  pass 1  look for a valid ENVELOPE (magic + CRC) anywhere
  pass 2  only if nothing was enveloped, accept a legacy (pre-envelope)
          payload, which has no checksum and is identified by heuristic

Without that split, an ordinary picture whose low bits happen to look
like text could shadow the real payload sitting in the next picture.

Run from anywhere:  python testing\\LSB2_docx\\decryption.py
Reads  embed.docx        (this folder)
Writes decrypt_text.txt  (this folder), prints the text
"""

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
for _p in (TESTING, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import docxcarrier                                       # noqa: E402
import textlayer                                         # noqa: E402
from common import envelope, lsbbytes                    # noqa: E402
from common.envelope import StegoError                   # noqa: E402

DOCUMENT = 'word/document.xml'


def _sources(data):
    """[(channel description, blob)] — every place a payload could live."""
    out = []
    for c in docxcarrier.carriers(data):
        try:
            _img, view = docxcarrier.read_pixels(data, c.name)
            out.append((f'the picture {c.name}', lsbbytes.extract(view)))
        except StegoError:
            continue                                   # nothing framed here
    z = docxcarrier.guard(data)
    blob = textlayer.extract(z.read(DOCUMENT).decode('utf-8'))
    if blob:
        out.append(('invisible characters in the document text', blob))
    return out


def _read(data, password=None):
    """(channel, text, info) from the first place holding a real payload."""
    found = _sources(data)

    for channel, blob in found:                        # pass 1: enveloped
        try:
            text, info = envelope.unpack(blob, password)
            return channel, text, info
        except envelope.NotEnveloped:
            continue
        # Anything else — bad CRC, missing password, wrong password — is a
        # real enveloped payload that we could not open. Report that rather
        # than hunting for another one and returning something misleading.

    for channel, blob in found:                        # pass 2: legacy
        try:
            text, info = envelope.unpack_legacy(blob)
            return channel, text, info
        except StegoError:
            continue

    raise StegoError('no hidden text found in this document')


def decrypt_docx(src, password=None):
    """(channel description, hidden text). Raises StegoError when empty."""
    data = src.read() if hasattr(src, 'read') else open(src, 'rb').read()
    channel, text, _info = _read(data, password)
    return channel, text


def extract_text(docx_bytes, password=None):
    """DOCX bytes in -> (channel description, hidden text)."""
    return decrypt_docx(io.BytesIO(docx_bytes), password)


def describe(docx_bytes, password=None):
    """(channel, text, info) — like extract_text but also reports the format."""
    return _read(docx_bytes, password)


def carrier_image(docx_bytes):
    """The carrier picture (BGR) for previewing, or None for text-only docs."""
    return docxcarrier.carrier_image(docx_bytes)


def main():
    src = os.path.join(HERE, 'embed.docx')
    if not os.path.exists(src):
        raise SystemExit('embed.docx not found — run encryption.py first')

    password = sys.argv[1] if len(sys.argv) > 1 else None
    with open(src, 'rb') as f:
        data = f.read()
    channel, text, info = describe(data, password)
    with open(os.path.join(HERE, 'decrypt_text.txt'), 'w', encoding='utf-8') as f:
        f.write(text)
    print(f'recovered {len(text.encode("utf-8"))} bytes from {channel} '
          f'[{info["mode"]}] -> "{text}"')
    print('written to decrypt_text.txt')


if __name__ == '__main__':
    main()
