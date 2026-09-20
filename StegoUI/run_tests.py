"""Integration tests for StegoUI — over real HTTP, against a live server.

These are not unit tests of the pipelines (see testing/LSB2_*/run_tests.py
for those). They prove the *server* still speaks to the rewritten DOCX and
PDF formats: that the new envelope, the optional encryption, the pikepdf
rewriter and the JPEG DCT carrier all survive the JSON/base64 boundary,
and that every failure still comes back as a readable 400 rather than a
500 or a wrong answer.

Run from anywhere:  python StegoUI\\run_tests.py
"""

import base64
import json
import os
import sys
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TESTING = os.path.join(ROOT, 'testing')
# LSB2_pdf as well: render_check.py lives beside the pipeline it verifies,
# and the API tests use it to prove an added carrier leaves pages untouched.
for _p in (TESTING, os.path.join(TESTING, 'LSB2_pdf'), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fixtures as F                                      # noqa: E402
from harness import Suite                                 # noqa: E402

ASCII = 'Good Afternoon'
UNICODE = 'Round 2 — café ₹500 ☕ 2026-09-20 ok!'
PW, WRONG = 'correct horse battery staple', 'wrong horse'

BASE = None                                               # set by serve()


def serve():
    """Start the real server on an ephemeral port, in this process."""
    import importlib.util
    from http.server import ThreadingHTTPServer

    spec = importlib.util.spec_from_file_location(
        'stegoui_server', os.path.join(HERE, 'server.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.Handler.log_message = lambda *a, **k: None         # quiet
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), mod.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f'http://127.0.0.1:{httpd.server_address[1]}'


def post(path, payload):
    """(status, parsed json)."""
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def url(data, mime='application/octet-stream'):
    return f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')


def raw(data_url):
    return base64.b64decode(data_url.split(',', 1)[1])


def main():
    global BASE
    httpd, BASE = serve()
    s = Suite('StegoUI integration (live HTTP)')
    try:
        run(s)
    finally:
        httpd.shutdown()
    return s.done()


def run(s):
    docx_plain = F.docx(images=[('image1.png', F.png(200, 150))])
    docx_text = F.docx(paragraphs=[F.LOREM * 6, F.LOREM * 4])
    pdf_flate = F.pdf([F.flate_image(200, 150)])
    pdf_jpeg = F.pdf([F.jpeg_image(320, 240)])
    cover = F.png(200, 150, seed=5)

    # ------------------------------------------------------------- static
    s.section('static routes')
    s.check('GET / serves the page',
            lambda: (lambda r: (r[0] == 200 and b'<title>' in r[1],
                                f'{r[0]}, {len(r[1])} bytes'))(get('/')))
    def password_fields():
        n = get('/')[1].count(b'type="password"')
        return n == 4, f'{n} password inputs (docx/pdf x embed/verify)'
    s.check('the page exposes the password fields', password_fields)
    s.check('GET /favicon.ico is handled',
            lambda: (lambda r: (r[0] == 204, str(r[0])))(get('/favicon.ico')))
    s.check('unknown route 404s',
            lambda: (lambda r: (r[0] == 404, str(r[0])))(get('/nope')))

    # --------------------------------------------------------- docx modes
    s.section('Word mode')

    def docx_round(doc, label, password=None):
        def go():
            body = {'doc': url(doc), 'text': UNICODE}
            if password:
                body['password'] = password
            st, j = post('/api/docx/embed', body)
            if st != 200:
                return False, f'embed {st}: {j.get("error")}'
            vbody = {'doc': j['doc']}
            if password:
                vbody['password'] = password
            st2, v = post('/api/docx/verify', vbody)
            return (st2 == 200 and v['text'] == UNICODE,
                    f'{j["stats"][:78]}')
        s.check(label, go)

    docx_round(docx_plain, 'picture carrier round trip')
    docx_round(docx_text, 'text-layer carrier round trip')
    docx_round(docx_plain, 'picture carrier, encrypted', PW)
    docx_round(docx_text, 'text-layer carrier, encrypted', PW)

    def docx_note_channel():
        st, j = post('/api/docx/embed', {'doc': url(docx_text), 'text': ASCII})
        return 'invisible' in j['note'] or 'retype' in j['note'], j['note'][:70]
    s.check('the warning is channel-specific', docx_note_channel)

    def docx_download_is_a_docx():
        st, j = post('/api/docx/embed', {'doc': url(docx_plain), 'text': ASCII})
        body = raw(j['doc'])
        return body[:2] == b'PK' and j['name'] == 'embed.docx', \
            f'{j["name"]}, {len(body)} bytes'
    s.check('the download is a real .docx', docx_download_is_a_docx)

    # ---------------------------------------------------------- pdf modes
    s.section('PDF mode')

    def pdf_round(doc, label, password=None):
        def go():
            body = {'doc': url(doc), 'text': UNICODE}
            if password:
                body['password'] = password
            st, j = post('/api/pdf/embed', body)
            if st != 200:
                return False, f'embed {st}: {j.get("error")}'
            vbody = {'doc': j['doc']}
            if password:
                vbody['password'] = password
            st2, v = post('/api/pdf/verify', vbody)
            return (st2 == 200 and v['text'] == UNICODE,
                    f'{j["stats"][:78]}')
        s.check(label, go)

    pdf_round(pdf_flate, 'lossless carrier round trip')
    pdf_round(pdf_jpeg, 'JPEG carrier round trip (DCT domain)')
    pdf_round(pdf_flate, 'lossless carrier, encrypted', PW)
    pdf_round(pdf_jpeg, 'JPEG carrier, encrypted', PW)

    def pdf_objstm():
        doc = F.pdf([F.flate_image(200, 150)], object_streams=True)
        st, j = post('/api/pdf/embed', {'doc': url(doc), 'text': ASCII})
        st2, v = post('/api/pdf/verify', {'doc': j['doc']})
        return v.get('text') == ASCII, 'xref + object streams through the API'
    s.check('modern-structure PDF works over HTTP', pdf_objstm)

    def pdf_preview_is_the_used_carrier():
        """The preview must show the image the payload went into."""
        doc = F.pdf([F.jpeg_image(320, 240, seed=1), F.flate_image(60, 40, seed=2)])
        st, j = post('/api/pdf/embed', {'doc': url(doc), 'text': ASCII})
        st2, v = post('/api/pdf/verify', {'doc': j['doc']})
        return j['preview'] == v['preview'], \
            'embed preview matches the carrier verify reports'
    s.check('the preview shows the carrier actually used',
            pdf_preview_is_the_used_carrier)

    def pdf_download_is_a_pdf():
        st, j = post('/api/pdf/embed', {'doc': url(pdf_flate), 'text': ASCII})
        body = raw(j['doc'])
        return body[:4] == b'%PDF' and j['name'] == 'embed.pdf', \
            f'{j["name"]}, {len(body)} bytes'
    s.check('the download is a real .pdf', pdf_download_is_a_pdf)

    # -------------------------------------------------------- image/text
    s.section('image and text modes (unchanged pipelines)')

    def text_in_image():
        st, j = post('/api/text/embed',
                     {'cover': url(cover, 'image/png'), 'text': UNICODE})
        st2, v = post('/api/text/verify', {'embed': j['embed']})
        return v.get('text') == UNICODE, 'text-in-image still round trips'
    s.check('text in image', text_in_image)

    for bits in (2, 4):
        def img_in_img(bits=bits):
            secret = F.png(40, 30, seed=9)
            st, j = post('/api/image/embed',
                         {'cover': url(cover, 'image/png'),
                          'secret': url(secret, 'image/png'), 'bits': bits})
            if st != 200:
                return False, f'{st}: {j.get("error")}'
            st2, v = post('/api/image/verify', {'embed': j['embed'], 'bits': bits})
            return st2 == 200 and 'secret' in v, f'{bits}-bit: {j["stats"][:50]}'
        s.check(f'image in image, {bits}-bit', img_in_img)

    # --------------------------------------------------- encryption paths
    s.section('password handling')

    def sealed(fmt, doc):
        st, j = post(f'/api/{fmt}/embed',
                     {'doc': url(doc), 'text': ASCII, 'password': PW})
        return j['doc']

    for fmt, doc in (('docx', docx_plain), ('pdf', pdf_flate)):
        def no_pw(fmt=fmt, doc=doc):
            st, j = post(f'/api/{fmt}/verify', {'doc': sealed(fmt, doc)})
            return st == 400 and 'encrypted' in j['error'], \
                f'{st} "{j.get("error", "")[:58]}"'
        s.check(f'{fmt}: verify without the password is a clean 400', no_pw)

        def bad_pw(fmt=fmt, doc=doc):
            st, j = post(f'/api/{fmt}/verify',
                         {'doc': sealed(fmt, doc), 'password': WRONG})
            return st == 400 and 'wrong password' in j['error'], \
                f'{st} "{j.get("error", "")[:58]}"'
        s.check(f'{fmt}: the wrong password is a clean 400', bad_pw)

        def blank_pw_is_absent(fmt=fmt, doc=doc):
            st, j = post(f'/api/{fmt}/embed',
                         {'doc': url(doc), 'text': ASCII, 'password': ''})
            st2, v = post(f'/api/{fmt}/verify', {'doc': j['doc']})
            return st2 == 200 and v['text'] == ASCII, \
                'an empty password box means "do not encrypt"'
        s.check(f'{fmt}: an empty password is treated as absent',
                blank_pw_is_absent)

        def plaintext_reports_mode(fmt=fmt, doc=doc):
            st, j = post(f'/api/{fmt}/embed', {'doc': url(doc), 'text': ASCII})
            st2, v = post(f'/api/{fmt}/verify', {'doc': j['doc']})
            return 'envelope v1' in v['stats'], v['stats'][-40:]
        s.check(f'{fmt}: verify reports the payload format', plaintext_reports_mode)

        def sealed_reports_mode(fmt=fmt, doc=doc):
            st, v = post(f'/api/{fmt}/verify',
                         {'doc': sealed(fmt, doc), 'password': PW})
            return 'encrypted' in v['stats'], v['stats'][-44:]
        s.check(f'{fmt}: verify reports an encrypted payload', sealed_reports_mode)

    # ------------------------------------------------------------ legacy
    s.section('legacy payloads through the API')

    def legacy_docx():
        """A file embedded before the envelope existed must still verify."""
        import io
        import zipfile
        import cv2
        import numpy as np
        from common import lsbbytes
        src = F.docx(images=[('image1.png', F.png(200, 150))])
        zin = zipfile.ZipFile(io.BytesIO(src))
        img = cv2.imdecode(np.frombuffer(zin.read('word/media/image1.png'),
                                         np.uint8), cv2.IMREAD_UNCHANGED)
        old = lsbbytes.embed(img, ASCII.encode('utf-8'))
        ok, buf = cv2.imencode('.png', old, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
            for n in zin.namelist():
                zout.writestr(zin.getinfo(n),
                              buf.tobytes() if n == 'word/media/image1.png'
                              else zin.read(n))
        st, v = post('/api/docx/verify', {'doc': url(out.getvalue())})
        return st == 200 and v['text'] == ASCII and 'legacy' in v['stats'], \
            v.get('stats', v.get('error', ''))[-42:]
    s.check('docx: a pre-envelope payload still verifies', legacy_docx)

    # -------------------------------------------------------- corruption
    s.section('corruption over the API')

    def corrupt_docx():
        import io
        import zipfile
        import cv2
        import numpy as np
        st, j = post('/api/docx/embed', {'doc': url(docx_plain), 'text': ASCII})
        data = raw(j['doc'])
        zin = zipfile.ZipFile(io.BytesIO(data))
        img = cv2.imdecode(np.frombuffer(zin.read('word/media/image1.png'),
                                         np.uint8), cv2.IMREAD_UNCHANGED)
        flat = img.reshape(-1)
        flat[60] ^= 1
        ok, buf = cv2.imencode('.png', flat.reshape(img.shape),
                               [cv2.IMWRITE_PNG_COMPRESSION, 9])
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
            for n in zin.namelist():
                zout.writestr(zin.getinfo(n),
                              buf.tobytes() if n == 'word/media/image1.png'
                              else zin.read(n))
        st2, v = post('/api/docx/verify', {'doc': url(out.getvalue())})
        return st2 == 400 and 'checksum' in v['error'], \
            f'{st2} "{v.get("error", "")[:58]}"'
    s.check('a damaged payload is a clean 400, not a wrong answer',
            corrupt_docx)

    # --------------------------------------------------- added PDF carrier
    s.section('PDF with nowhere to hide: a carrier is added, and said so')

    text_only_pdf = F.pdf([])
    tiny_image_pdf = F.pdf([F.flate_image(32, 24)])

    def added_carrier(label, doc, text, password=None):
        """Embed, then assert the round trip AND that the user was warned."""
        def go():
            body = {'doc': url(doc), 'text': text}
            if password:
                body['password'] = password
            st, j = post('/api/pdf/embed', body)
            if st != 200:
                return False, f'{st} "{j.get("error", "")[:60]}"'
            if not j.get('added_carrier'):
                return False, f'did not flag an added carrier: {j["stats"][:60]}'
            note = j.get('note', '')
            # The warning has to name both costs, not just mention one.
            warned = ('never drawn' in note
                      and ('rebuilds' in note or 'optimize' in note)
                      and 'inspects the file structure' in note)
            if not warned:
                return False, f'warning incomplete: "{note[:70]}"'
            v_body = {'doc': j['doc']}
            if password:
                v_body['password'] = password
            st2, v = post('/api/pdf/verify', v_body)
            ok = (st2 == 200 and v['text'] == text
                  and 'carrier image' in v['stats'])
            return ok, j['stats'][:74]
        s.check(label, go)

    added_carrier('pdf: a text-only document gets a carrier', text_only_pdf, ASCII)
    added_carrier('pdf: a document whose image is too small gets one too',
                  tiny_image_pdf, 'x' * 5000)
    added_carrier('pdf: an encrypted payload gets one as well',
                  text_only_pdf, UNICODE, PW)

    def real_image_is_not_flagged():
        """A document that had room must NOT claim a carrier was added."""
        st, j = post('/api/pdf/embed', {'doc': url(pdf_flate), 'text': ASCII})
        return (st == 200 and not j.get('added_carrier')
                and 'never drawn' not in j.get('note', '')), \
            f'flag {j.get("added_carrier")!r}, note "{j.get("note", "")[:46]}"'
    s.check('pdf: using a real image is not flagged as an added carrier',
            real_image_is_not_flagged)

    def carrier_does_not_change_the_page():
        """The whole claim, checked over the API rather than in-process."""
        import render_check as R
        if not all(R.available().values()):
            return True, 'renderer unavailable — skipped'
        st, j = post('/api/pdf/embed', {'doc': url(text_only_pdf), 'text': UNICODE})
        return R.renders_identically(text_only_pdf, raw(j['doc']))
    s.check('pdf: the added carrier leaves every page pixel-identical',
            carrier_does_not_change_the_page)

    # -------------------------------------------------------- rejections
    s.section('clean rejections (400 with a message, never 500)')

    cases = [
        ('docx: not a docx', '/api/docx/embed',
         {'doc': url(b'hello world'), 'text': ASCII}, 'not a .docx'),
        ('docx: password-protected', '/api/docx/embed',
         {'doc': url(F.docx_encrypted()), 'text': ASCII}, 'password-protected'),
        ('docx: digitally signed', '/api/docx/embed',
         {'doc': url(F.docx(images=[('i.png', F.png(80, 60))], signed=True)),
          'text': ASCII}, 'signed'),
        ('docx: edit-protected', '/api/docx/embed',
         {'doc': url(F.docx(images=[('i.png', F.png(80, 60))], protected=True)),
          'text': ASCII}, 'editing protection'),
        ('docx: over capacity', '/api/docx/embed',
         {'doc': url(F.docx(images=[('i.png', F.png(32, 24))])),
          'text': 'x' * 5000}, 'too long'),
        ('docx: empty text', '/api/docx/embed',
         {'doc': url(docx_plain), 'text': ''}, 'enter some text'),
        ('docx: no document', '/api/docx/embed',
         {'doc': '', 'text': ASCII}, 'upload a document'),
        ('docx: clean file has no payload', '/api/docx/verify',
         {'doc': url(docx_plain)}, 'no hidden text'),
        ('pdf: not a pdf', '/api/pdf/embed',
         {'doc': url(b'hello world'), 'text': ASCII}, 'not a .pdf'),
        ('pdf: encrypted', '/api/pdf/embed',
         {'doc': url(F.pdf([F.flate_image(100, 80)], encrypt=True)),
          'text': ASCII}, 'password-protected'),
        ('pdf: digitally signed', '/api/pdf/embed',
         {'doc': url(F.pdf([F.flate_image(100, 80)], signed=True)),
          'text': ASCII}, 'signed'),
        # "no usable image" and "over capacity" are no longer rejections:
        # the pipeline adds a carrier image instead. They are covered as
        # successes in the "added carrier" section below.
        ('pdf: empty text', '/api/pdf/embed',
         {'doc': url(pdf_flate), 'text': ''}, 'enter some text'),
        ('pdf: clean file has no payload', '/api/pdf/verify',
         {'doc': url(pdf_flate)}, 'no hidden text'),
        ('image: bad bit depth', '/api/image/embed',
         {'cover': url(cover, 'image/png'), 'secret': url(cover, 'image/png'),
          'bits': 3}, 'bits must be'),
    ]
    for label, path, body, expect in cases:
        def go(path=path, body=body, expect=expect):
            st, j = post(path, body)
            msg = j.get('error', '')
            return (st == 400 and expect.lower() in msg.lower(),
                    f'{st} "{msg[:62]}"')
        s.check(label, go)

    def no_500s():
        """Nothing above should ever have produced a 500."""
        st, j = post('/api/docx/embed', {'doc': url(b'PK\x03\x04junk'),
                                         'text': ASCII})
        return st == 400, f'corrupt zip -> {st} "{j.get("error", "")[:48]}"'
    s.check('a corrupt archive is 400, not 500', no_500s)


if __name__ == '__main__':
    sys.exit(main())
