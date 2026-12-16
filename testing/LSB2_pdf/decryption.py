"""Recover the hidden text from embed.pdf.

A PDF can hold dozens of images, so every usable one is tried — both
lossless and JPEG carriers, since JPEG payloads now live in the DCT
coefficients rather than in pixels.

Two passes, same reason as the Word reader: an enveloped payload
(magic + CRC) anywhere in the file beats a legacy (pre-envelope) payload
guessed at by heuristic, so an ordinary picture cannot shadow the real
one.

Run from anywhere:  python testing\\LSB2_pdf\\decryption.py
Reads  embed.pdf         (this folder)
Writes decrypt_text.txt  (this folder), prints the text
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
from common.envelope import StegoError                    # noqa: E402


def _blobs(pdf_bytes):
    """[(carrier, blob)] for every image that has something framed in it."""
    out = []
    for carrier in pdfc.carriers(pdf_bytes):
        try:
            out.append((carrier, pdfc.extract_blob(pdf_bytes, carrier)))
        except StegoError:
            continue
    return out


def describe(pdf_bytes, password=None):
    """(text, carrier, info). Raises StegoError when there is no payload."""
    found = _blobs(pdf_bytes)
    for carrier, blob in found:                       # pass 1: enveloped
        try:
            text, info = envelope.unpack(blob, password)
            return text, carrier, info
        except envelope.NotEnveloped:
            continue
        # Bad CRC, missing password and wrong password all propagate: they
        # mean a real payload we could not open, not "keep looking".
    for carrier, blob in found:                       # pass 2: legacy
        try:
            text, info = envelope.unpack_legacy(blob)
            return text, carrier, info
        except StegoError:
            continue
    raise StegoError('no hidden text found in this PDF')


def extract_text(pdf_bytes, password=None):
    """PDF bytes in -> (hidden text, carrier it came from)."""
    text, carrier, _info = describe(pdf_bytes, password)
    return text, carrier


def main():
    src = os.path.join(HERE, 'embed.pdf')
    if not os.path.exists(src):
        raise SystemExit('embed.pdf not found — run encryption.py first')

    password = sys.argv[1] if len(sys.argv) > 1 else None
    with open(src, 'rb') as f:
        text, carrier, info = describe(f.read(), password)
    with open(os.path.join(HERE, 'decrypt_text.txt'), 'w', encoding='utf-8') as f:
        f.write(text)
    print(f'recovered {len(text.encode("utf-8"))} bytes from {carrier.channel} '
          f'(object {carrier.num}, {carrier.kind}) [{info["mode"]}] -> "{text}"')
    print('written to decrypt_text.txt')


if __name__ == '__main__':
    main()
