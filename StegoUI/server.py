"""StegoUI — localhost web UI for the LSB-2 steganography pipelines.

Serves a single-page UI plus a JSON API on http://localhost:8000 and
reuses the exact encrypt/decrypt implementations from
testing/LSB2_image (image in image) and testing/LSB2_text (text in
image) — no algorithm code is duplicated here.

Run (foreground, blocks until Ctrl+C):
  python StegoUI\\server.py [port]        (default port 8000)

Run (detached, survives the launching terminal closing):
  python StegoUI\\server.py --up [port]    builds/starts the server
  python StegoUI\\server.py --down [port]  stops it (default port 8000)

--up writes its PID to StegoUI/.server.pid and its output to
StegoUI/.server.log; --down reads that PID file and, if it is stale
or missing, falls back to killing whatever is listening on the port.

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
import subprocess
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAX_BODY = 64 * 1024 * 1024
PID_FILE = os.path.join(HERE, '.server.pid')
LOG_FILE = os.path.join(HERE, '.server.log')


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


def image_password(req, bits):
    """The image password only exists on the 4-bit channel — the 2-bit layout
    has no header field to put one in."""
    password = read_password(req)
    if password and bits != 4:
        raise ValueError('a password needs 4-bit depth — switch the bit depth '
                         'to 4-bit, or clear the password box')
    return password


def api_image_embed(req):
    bits = read_bits(req)
    password = image_password(req, bits)
    cover = read_image(req.get('cover', ''), 'cover image')
    secret = read_image(req.get('secret', ''), 'secret image')
    embed = img_enc.encrypt(cover, secret, bits, password=password)
    used = img_enc.header_channels(bits) + secret.size
    if bits != 4:
        note = 'Keep it as PNG — re-saving as JPEG destroys the hidden payload.'
    elif password:
        note = ('Hidden with the improved 4-bit channel and encrypted with your '
                'password. Keep the password: there is no way to recover the '
                'secret without it. Keep the file as PNG — re-saving as JPEG '
                'destroys the payload.')
    else:
        note = ('Hidden with the improved 4-bit channel: the payload is spread '
                'across the whole cover and scrambled so the secret\'s own '
                'pattern does not show through. That is a visual measure, not '
                'encryption — the seed is stored in the image, so anyone can '
                'undo it. Add a password if the secret needs to stay secret. '
                'Keep the file as PNG — re-saving as JPEG destroys the payload.')
    return {
        'embed': png_data_url(embed),
        'stats': f'LSB-{bits} · {secret.shape[1]}×{secret.shape[0]} secret embedded into '
                 f'{embed.shape[1]}×{embed.shape[0]} cover — '
                 f'{100 * used / embed.size:.1f}% of channels used'
                 + (' · encrypted' if password else ''),
        'note': note,
        'encrypted': bool(password),
    }


def api_image_verify(req):
    bits = read_bits(req)
    password = image_password(req, bits)
    embed = read_image(req.get('embed', ''), 'embedded image')
    rng = np.random.default_rng(img_dec.SEED)
    cover, secret = img_dec.decrypt(embed, rng, bits, password=password)
    return {
        'cover': png_data_url(cover),
        'secret': png_data_url(secret),
        'stats': f'LSB-{bits} · recovered secret {secret.shape[1]}×{secret.shape[0]}, '
                 f'cover {cover.shape[1]}×{cover.shape[0]}'
                 + (' · decrypted with the password' if password else ''),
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


def _run(port):
    """Foreground, blocking — unchanged behaviour of plain `server.py [port]`."""
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    print(f'StegoUI running at http://localhost:{port}   (Ctrl+C to stop)')
    server.serve_forever()


# --------------------------------------------------------------------------
# --up / --down — detached process management, so closing the terminal that
# started the server does not stop it, and a later session (which has no
# memory of that terminal) can still find and stop it.
# --------------------------------------------------------------------------

def _is_serving(port):
    """True if something StegoUI-shaped is already answering on this port."""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def _wait_until_serving(port, tries=15, delay=0.35):
    for _ in range(tries):
        if _is_serving(port):
            return True
        time.sleep(delay)
    return False


def _read_pid():
    try:
        with open(PID_FILE) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid):
    """Process existence check, no permission to signal it required."""
    if os.name == 'nt':
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pids_on_port(port):
    """Fallback for a server with no (or a stale) pidfile: whatever is
    LISTENing on the port, found the same way a human would from a shell."""
    pids = set()
    try:
        if os.name == 'nt':
            out = subprocess.run(['netstat', '-ano'], capture_output=True,
                                 text=True, timeout=5).stdout
            for line in out.splitlines():
                parts = line.split()
                if (len(parts) == 5 and parts[0] == 'TCP'
                        and parts[1].endswith(f':{port}') and parts[3] == 'LISTENING'):
                    pids.add(int(parts[4]))
        else:
            out = subprocess.run(['lsof', '-ti', f'tcp:{port}'], capture_output=True,
                                 text=True, timeout=5).stdout
            pids.update(int(x) for x in out.split())
    except Exception:
        pass
    return pids


def _kill(pid):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True)
        return
    import signal
    try:
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.4)
        if _pid_alive(pid):
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def cmd_up(port):
    """Build/start the server detached, so it outlives this terminal."""
    if _is_serving(port):
        print(f'StegoUI already running at http://localhost:{port}')
        return
    popen_kwargs = {}
    if os.name == 'nt':
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        popen_kwargs['creationflags'] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs['start_new_session'] = True
    log = open(LOG_FILE, 'ab')
    proc = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), str(port)],
        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        **popen_kwargs)
    with open(PID_FILE, 'w') as f:
        f.write(str(proc.pid))
    if _wait_until_serving(port):
        print(f'StegoUI up at http://localhost:{port}   (pid {proc.pid})')
    else:
        print(f'StegoUI did not come up in time — check {LOG_FILE}')
        sys.exit(1)


def cmd_down(port):
    """Stop the server: the tracked pid if it is still ours, else whatever
    is actually listening on the port — so this works even for a server
    that was started some other way (no pidfile, or one from a dead run)."""
    pid = _read_pid()
    stopped = []
    if pid and _pid_alive(pid):
        _kill(pid)
        stopped.append(pid)
    for p in _pids_on_port(port):
        if p not in stopped:
            _kill(p)
            stopped.append(p)
    try:
        os.remove(PID_FILE)
    except OSError:
        pass
    if stopped:
        print(f'StegoUI stopped (pid {", ".join(map(str, stopped))})')
    else:
        print(f'StegoUI is not running on port {port}')


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == '--up':
        cmd_up(int(argv[1]) if len(argv) > 1 else 8000)
    elif argv and argv[0] == '--down':
        cmd_down(int(argv[1]) if len(argv) > 1 else 8000)
    else:
        _run(int(argv[0]) if argv else 8000)


if __name__ == '__main__':
    main()
