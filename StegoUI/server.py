"""StegoUI — localhost web UI for the LSB-2 steganography pipelines.

Serves a single-page UI plus a JSON API on http://localhost:8000 and
reuses the exact encrypt/decrypt implementations from
testing/LSB2_image (image in image) and testing/LSB2_text (text in
image) — no algorithm code is duplicated here.

Run:  python StegoUI\\server.py [port]      (default port 8000)

Zero new dependencies: stdlib http.server + the repo's cv2/numpy.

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
    ok, buf = cv2.imencode('.png', img)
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


ROUTES = {
    '/api/image/embed': api_image_embed,
    '/api/image/verify': api_image_verify,
    '/api/text/embed': api_text_embed,
    '/api/text/verify': api_text_verify,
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
