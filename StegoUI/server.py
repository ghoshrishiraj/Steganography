"""StegoUI — localhost web UI for the LSB-2 steganography pipelines.

Serves a single-page UI plus a JSON API on http://localhost:8000 and
reuses the exact encrypt/decrypt implementations from
testing/LSB2_image (image in image) and testing/LSB2_text (text in
image) — no algorithm code is duplicated here.

Run:  python StegoUI\\server.py [port]      (default port 8000)

Image modes need only stdlib http.server + the repo's cv2/numpy; the
document modes additionally need pikepdf, jpeglib and cryptography.

API (JSON in, JSON out; images travel as base64 PNG data URLs):
  POST /api/image/embed   {cover, secret}  -> {embed, stats}
  POST /api/image/verify  {embed}          -> {cover, secret, stats}
  POST /api/text/embed    {cover, text}    -> {embed, stats}
  POST /api/text/verify   {embed}          -> {text, cover}
Errors come back as {error: message} with HTTP 400 (bad input /
capacity rejected / not a stego image) or 500.
"""

import base64
import importlib.util
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAX_BODY = 64 * 1024 * 1024


def _load(alias, *rel):
    """Load a repo module under a unique alias (both pipelines have
    files named encryption.py/decryption.py, so plain imports collide)."""
    spec = importlib.util.spec_from_file_location(alias, os.path.join(ROOT, *rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


img_enc = _load('lsb2_image_enc', 'testing', 'LSB2_image', 'encryption.py')
img_dec = _load('lsb2_image_dec', 'testing', 'LSB2_image', 'decryption.py')
txt_enc = _load('lsb2_text_enc', 'testing', 'LSB2_text', 'encryption.py')
txt_dec = _load('lsb2_text_dec', 'testing', 'LSB2_text', 'decryption.py')
docx_enc = _load('lsb2_docx_enc', 'testing', 'LSB2_docx', 'encryption.py')
docx_dec = _load('lsb2_docx_dec', 'testing', 'LSB2_docx', 'decryption.py')
pdf_enc = _load('lsb2_pdf_enc', 'testing', 'LSB2_pdf', 'encryption.py')
pdf_dec = _load('lsb2_pdf_dec', 'testing', 'LSB2_pdf', 'decryption.py')
pdf_carrier = _load('lsb2_pdf_carrier', 'testing', 'LSB2_pdf', 'pdfcarrier.py')

DOCX_MIME = ('application/vnd.openxmlformats-officedocument'
             '.wordprocessingml.document')


def read_image(data_url, what):
    try:
        b64 = data_url.split(',', 1)[1] if ',' in data_url else data_url
        buf = np.frombuffer(base64.b64decode(b64), np.uint8)
    except Exception:
        raise ValueError(f'{what}: could not read the uploaded data')
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f'{what}: not a decodable image file')
    return img


def png_data_url(img):
    # Level 9: imencode's default produces a far larger PNG than the source
    ok, buf = cv2.imencode('.png', img, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    if not ok:
        raise ValueError('could not encode the result as PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.tobytes()).decode('ascii')


def read_bits(req):
    bits = req.get('bits', 2)
    if bits not in (2, 4):
        raise ValueError('bits must be 2 or 4')
    return bits


def api_image_embed(req):
    bits = read_bits(req)
    cover = read_image(req.get('cover', ''), 'cover image')
    secret = read_image(req.get('secret', ''), 'secret image')
    embed = img_enc.encrypt(cover, secret, bits)
    used = img_enc.HEADER_SLOTS + secret.size
    return {
        'embed': png_data_url(embed),
        'stats': f'LSB-{bits} · {secret.shape[1]}×{secret.shape[0]} secret embedded into '
                 f'{embed.shape[1]}×{embed.shape[0]} cover — '
                 f'{100 * used / embed.size:.1f}% of channels used',
    }


def api_image_verify(req):
    bits = read_bits(req)
    embed = read_image(req.get('embed', ''), 'embedded image')
    rng = np.random.default_rng(img_dec.SEED)
    cover, secret = img_dec.decrypt(embed, rng, bits)
    return {
        'cover': png_data_url(cover),
        'secret': png_data_url(secret),
        'stats': f'LSB-{bits} · recovered secret {secret.shape[1]}×{secret.shape[0]}, '
                 f'cover {cover.shape[1]}×{cover.shape[0]}',
    }


def api_text_embed(req):
    cover = read_image(req.get('cover', ''), 'cover image')
    text = req.get('text', '')
    if not text:
        raise ValueError('enter some text to embed')
    embed = txt_enc.encrypt(cover, text)
    n = len(text.encode('utf-8'))
    used = txt_enc.HEADER_SLOTS + n * 4
    return {
        'embed': png_data_url(embed),
        'stats': f'{n} bytes embedded into {embed.shape[1]}×{embed.shape[0]} '
                 f'cover — {100 * used / embed.size:.4f}% of channels used',
    }


def api_text_verify(req):
    embed = read_image(req.get('embed', ''), 'embedded image')
    rng = np.random.default_rng(txt_dec.SEED)
    cover, text = txt_dec.decrypt(embed, rng)
    return {'text': text, 'cover': png_data_url(cover)}


def read_doc(req):
    """Decode the uploaded document (base64 data URL) to raw bytes."""
    data_url = req.get('doc', '')
    try:
        b64 = data_url.split(',', 1)[1] if ',' in data_url else data_url
        data = base64.b64decode(b64)
    except Exception:
        raise ValueError('could not read the uploaded document')
    if not data:
        raise ValueError('upload a document first')
    return data


def doc_url(data, mime):
    return f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')


def read_text(req):
    text = req.get('text', '')
    if not text:
        raise ValueError('enter some text to embed')
    return text


def read_password(req):
    """Optional passphrase. Absent or blank means "do not encrypt"."""
    pw = req.get('password') or None
    if pw is not None and not isinstance(pw, str):
        raise ValueError('password must be text')
    return pw


def sealed_note(password):
    return (' · sealed with AES-256-GCM — without the password the text '
            'cannot be read' if password else '')


def api_docx_embed(req):
    # No magic-byte pre-check here on purpose: the pipeline's own guard
    # returns the same "that is not a .docx file" for non-ZIP input, and
    # better messages for the cases that DO start with other magic — a
    # password-protected document is an OLE container, and a pre-check
    # would shadow that with a misleading answer.
    doc, text = read_doc(req), read_text(req)
    password = read_password(req)
    out, channel = docx_enc.embed_bytes(doc, text, password)
    n = len(text.encode('utf-8'))
    img = docx_dec.carrier_image(out)             # None for text-only documents
    note = ('Do not re-save it from Word — compressing pictures destroys the payload.'
            if img is not None else
            'Do not retype the text or paste it as plain text — that strips the '
            'invisible characters. Editing around them is fine.')
    if password:
        note += ' Keep the password: there is no way to recover the text without it.'
    return {
        'doc': doc_url(out, DOCX_MIME),
        'name': 'embed.docx',
        'preview': png_data_url(img) if img is not None else None,
        'stats': f'{n} bytes hidden in {channel}{sealed_note(password)} — '
                 f'the document reads the same',
        'note': note,
    }


def api_docx_verify(req):
    doc = read_doc(req)
    channel, text, info = docx_dec.describe(doc, read_password(req))
    img = docx_dec.carrier_image(doc)             # None for text-only documents
    return {'text': text,
            'preview': png_data_url(img) if img is not None else None,
            'stats': f'recovered from {channel} [{info["mode"]}]'}


def api_pdf_embed(req):
    doc, text = read_doc(req), read_text(req)
    password = read_password(req)
    if not doc.startswith(b'%PDF'):
        raise ValueError('that is not a .pdf file')
    out, carrier = pdf_enc.embed_bytes(doc, text, password)
    n = len(text.encode('utf-8'))
    # Preview the image the payload actually went into. pick(out, 0) would
    # return the preferred carrier, which after a JPEG embed is not
    # necessarily the one that was used.
    _text, used, _info = pdf_dec.describe(out, password)
    pixels = pdf_carrier.read_pixels(out, used)
    grew = (len(out) - len(doc)) / 1024

    if carrier.synthetic:
        # This PDF had nowhere to put the payload, so the pipeline added a
        # carrier. That is a materially different deal from editing a
        # picture the document already had, and the user has to be told:
        # nothing on the page changes, but the payload is easy to strip
        # and the carrier is easy to spot.
        where = (f'an added {carrier.w}×{carrier.h} carrier image that is '
                 f'never drawn')
        note = ('This PDF had no picture with room, so a carrier image was '
                'added. It is never drawn — every page looks exactly as it '
                'did. Two costs: anything that rebuilds the PDF (print-to-'
                'PDF, converters, some "optimize" and redaction tools) takes '
                'the payload with it, and the carrier is plainly visible to '
                'anyone who inspects the file structure. It hides the text '
                'from a reader, not from an inspector.')
    else:
        kind = (' · JPEG edited in the DCT domain (still a JPEG)'
                if carrier.kind == 'jpeg' else '')
        where = f'image {carrier.w}×{carrier.h}{kind}'
        note = ('Keep it as-is — optimizing or re-printing the PDF '
                'recompresses the picture and destroys the payload.')
    if password:
        note += (' Keep the password: there is no way to recover the text '
                 'without it.')

    return {
        'doc': doc_url(out, 'application/pdf'),
        'name': 'embed.pdf',
        'preview': png_data_url(cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)),
        'stats': f'{n} bytes hidden in {where}{sealed_note(password)} — '
                 f'page text and layout unchanged, file {grew:+.0f} KB',
        'note': note,
        'added_carrier': bool(carrier.synthetic),
    }


def api_pdf_verify(req):
    doc = read_doc(req)
    if not doc.startswith(b'%PDF'):
        raise ValueError('that is not a .pdf file')
    text, carrier, info = pdf_dec.describe(doc, read_password(req))
    pixels = pdf_carrier.read_pixels(doc, carrier)
    return {'text': text,
            'preview': png_data_url(cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)),
            'stats': f'recovered from {carrier.channel} [{info["mode"]}]'}


ROUTES = {
    '/api/image/embed': api_image_embed,
    '/api/image/verify': api_image_verify,
    '/api/text/embed': api_text_embed,
    '/api/text/verify': api_text_verify,
    '/api/docx/embed': api_docx_embed,
    '/api/docx/verify': api_docx_verify,
    '/api/pdf/embed': api_pdf_embed,
    '/api/pdf/verify': api_pdf_verify,
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ('/', '/index.html'):
            with open(os.path.join(HERE, 'index.html'), 'rb') as f:
                body = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == '/favicon.ico':
            self.send_response(204)
            self.end_headers()
        else:
            self.send_error(404)

    def do_POST(self):
        route = ROUTES.get(self.path)
        if route is None:
            self.send_error(404)
            return
        length = int(self.headers.get('Content-Length', 0))
        if length > MAX_BODY:
            self._json(413, {'error': 'upload too large (64 MB limit)'})
            return
        try:
            req = json.loads(self.rfile.read(length) or b'{}')
            self._json(200, route(req))
        except (ValueError, SystemExit) as e:      # bad input / capacity rejected
            self._json(400, {'error': str(e)})
        except Exception as e:
            self._json(500, {'error': f'internal error: {e}'})

    def _json(self, status, obj):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print(f'{self.address_string()} - {fmt % args}')


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    print(f'StegoUI running at http://localhost:{port}   (Ctrl+C to stop)')
    server.serve_forever()


if __name__ == '__main__':
    main()
