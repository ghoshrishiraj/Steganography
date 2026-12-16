"""Test suite for the Word channel.

Covers what the earlier prototype never checked: corrupted payloads,
false positives on clean documents, the exact capacity boundary, packages
with several pictures, awkward PNG colour models, and the guards for
signed / encrypted / protected files.

Run from anywhere:  python testing\\LSB2_docx\\run_tests.py
"""

import io
import os
import sys
import zipfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
for _p in (TESTING, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import docxcarrier                                        # noqa: E402
import encryption as enc                                  # noqa: E402
import decryption as dec                                  # noqa: E402
import fixtures as F                                      # noqa: E402
import textlayer                                          # noqa: E402
from common import envelope, lsbbytes, pngtools           # noqa: E402
from harness import Suite                                 # noqa: E402

ASCII = 'Good Afternoon'
UNICODE = 'Round 2 — café ₹500 ☕ 2026-09-20 ok!'


def parts(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n) for n in z.namelist()}


def visible_text(data):
    xml = parts(data)['word/document.xml'].decode('utf-8')
    return textlayer.strip(xml)


def main():
    s = Suite('LSB2_docx')

    # ---------------------------------------------------------- round trip
    s.section('round trip')
    doc = F.docx(images=[('image1.png', F.png(200, 150))])
    for label, text in (('ascii', ASCII), ('utf-8 multibyte', UNICODE)):
        def go(text=text):
            out, channel = enc.embed_bytes(doc, text)
            got_channel, got = dec.extract_text(out)
            return got == text, f'{channel} -> "{got[:28]}"'
        s.check(f'picture channel, {label}', go)

    def fmt():
        out, _ = enc.embed_bytes(doc, ASCII)
        _c, _t, info = dec.describe(out)
        return info['mode'] == 'envelope v1', info['mode']
    s.check('payload uses the versioned envelope', fmt)

    # ------------------------------------------------------ confidentiality
    s.section('optional encryption')
    PW, WRONG = 'correct horse battery staple', 'Correct Horse Battery Staple'

    def sealed_roundtrip():
        out, channel = enc.embed_bytes(doc, UNICODE, PW)
        _ch, got, info = dec.describe(out, PW)
        return got == UNICODE and info['encrypted'], info['mode']
    s.check('encrypted round trip', sealed_roundtrip)

    def not_in_clear():
        """The plaintext must not survive anywhere in the output file."""
        secret = 'SENSITIVE-MARKER-9137'
        out, _ = enc.embed_bytes(doc, secret, PW)
        img = cv2.imdecode(np.frombuffer(parts(out)['word/media/image1.png'],
                                         np.uint8), cv2.IMREAD_UNCHANGED)
        raw = lsbbytes.extract(img)
        return secret.encode() not in out and secret.encode() not in raw, \
            'plaintext absent from the file and from the raw LSB blob'
    s.check('the plaintext is not recoverable without the password',
            not_in_clear)

    s.rejects('reading without the password is refused',
              lambda: dec.extract_text(enc.embed_bytes(doc, ASCII, PW)[0]),
              'encrypted')
    s.rejects('the wrong password is rejected, not guessed at',
              lambda: dec.extract_text(enc.embed_bytes(doc, ASCII, PW)[0], WRONG),
              'wrong password')

    def salt_is_fresh():
        a, _ = enc.embed_bytes(doc, ASCII, PW)
        b, _ = enc.embed_bytes(doc, ASCII, PW)
        return a != b, 'a fresh salt and nonce each time (so output differs)'
    s.check('encryption is randomised per embed', salt_is_fresh)

    def tamper_sealed():
        out, _ = enc.embed_bytes(doc, ASCII, PW)
        p = parts(out)
        img = cv2.imdecode(np.frombuffer(p['word/media/image1.png'], np.uint8),
                           cv2.IMREAD_UNCHANGED)
        flat = img.reshape(-1)
        flat[90] ^= 1                                 # inside the ciphertext
        return _rebuild(out, 'word/media/image1.png',
                        docxcarrier.encode_png(p['word/media/image1.png'],
                                               flat.reshape(img.shape)))
    s.rejects('a tampered ciphertext is caught by the CRC first',
              lambda: dec.extract_text(tamper_sealed(), PW), 'checksum')

    def aad_binding():
        """Flipping FLAGS after the fact must fail the GCM tag, not decode."""
        blob = bytearray(envelope.pack(ASCII, PW))
        blob[5] = 0                                   # clear the encrypted flag
        import zlib as _z
        body = bytes(blob[4:6]) + bytes(blob[6:10]) + bytes(blob[14:])
        blob[10:14] = _z.crc32(body).to_bytes(4, 'big')   # repair the CRC
        try:
            envelope.unpack(bytes(blob), PW)
            return False, 'header tampering was accepted'
        except SystemExit as e:
            return 'utf-8' in str(e).lower() or 'password' in str(e).lower(), \
                f'"{str(e)[:60]}"'
    s.check('header fields are bound into the ciphertext', aad_binding)

    def capacity_cost():
        return envelope.overhead(PW) - envelope.overhead() == 44, \
            f'{envelope.overhead()} -> {envelope.overhead(PW)} bytes of framing'
    s.check('encryption costs exactly 44 extra bytes', capacity_cost)

    def sealed_exact_capacity():
        room = docxcarrier.carriers(cap_doc_probe)[0].capacity - 44
        text = 'E' * room
        out, _ = enc.embed_bytes(cap_doc_probe, text, PW)
        _ch, got = dec.extract_text(out, PW)
        return got == text, f'{room} bytes sealed into a 64x48 carrier'
    cap_doc_probe = F.docx(images=[('image1.png', F.png(64, 48))])
    s.check('an encrypted payload can fill the carrier exactly',
            sealed_exact_capacity)

    s.rejects('an encrypted payload one byte over capacity is refused',
              lambda: enc.embed_bytes(
                  cap_doc_probe,
                  'E' * (docxcarrier.carriers(cap_doc_probe)[0].capacity - 43),
                  PW), 'too long')

    def sealed_textlayer():
        d = F.docx(paragraphs=[F.LOREM * 6, F.LOREM * 4])
        out, channel = enc.embed_bytes(d, 'sealed in the text layer', PW)
        _ch, got, info = dec.describe(out, PW)
        return got == 'sealed in the text layer' and info['encrypted'], channel
    s.check('the text layer carries encrypted payloads too', sealed_textlayer)

    def plaintext_with_password():
        """A password supplied for a plaintext payload is simply unused."""
        out, _ = enc.embed_bytes(doc, ASCII)
        _ch, got, info = dec.describe(out, PW)
        return got == ASCII and not info['encrypted'], info['mode']
    s.check('a password on a plaintext payload is harmless',
            plaintext_with_password)

    # ------------------------------------------------------ multi-carrier
    s.section('multiple carriers')
    multi = F.docx(images=[('big.png', F.png(300, 220, seed=1)),
                           ('small.png', F.png(60, 40, seed=2)),
                           ('mid.png', F.png(120, 90, seed=3))])

    def smallest_that_fits():
        out, channel = enc.embed_bytes(multi, ASCII)
        return 'small.png' in channel, channel
    s.check('smallest picture with room is used', smallest_that_fits)

    def spills_to_bigger():
        cap_small = next(c.capacity for c in docxcarrier.carriers(multi)
                         if c.name.endswith('small.png'))
        text = 'x' * (cap_small + 1)
        out, channel = enc.embed_bytes(multi, text)
        _ch, got = dec.extract_text(out)
        return got == text and 'small.png' not in channel, channel
    s.check('payload too big for the small one moves up', spills_to_bigger)

    def untouched_parts():
        out, channel = enc.embed_bytes(multi, ASCII)
        a, b = parts(multi), parts(out)
        changed = [n for n in a if a[n] != b.get(n)]
        return changed == ['word/media/small.png'], f'changed: {changed}'
    s.check('every other part is byte-identical', untouched_parts)

    # ----------------------------------------------------- exact capacity
    s.section('exact capacity')
    cap_doc = F.docx(images=[('image1.png', F.png(64, 48))])
    cap = docxcarrier.carriers(cap_doc)[0].capacity

    def exact():
        text = 'A' * cap
        out, _ = enc.embed_bytes(cap_doc, text)
        _ch, got = dec.extract_text(out)
        return got == text, f'{cap} bytes embedded and recovered'
    s.check('exactly at capacity succeeds', exact)

    s.rejects('one byte over capacity is refused',
              lambda: enc.embed_bytes(cap_doc, 'A' * (cap + 1)),
              'too long')
    s.rejects('empty text is refused',
              lambda: enc.embed_bytes(cap_doc, ''), 'empty')

    # ---------------------------------------------------------- corruption
    s.section('corruption')

    def flip_at(index):
        """Flip one LSB at a given flat channel offset in the carrier."""
        out, _ = enc.embed_bytes(doc, ASCII)
        p = parts(out)
        img = cv2.imdecode(np.frombuffer(p['word/media/image1.png'], np.uint8),
                           cv2.IMREAD_UNCHANGED)
        flat = img.reshape(-1)
        flat[index] ^= 1
        return _rebuild(out, 'word/media/image1.png',
                        docxcarrier.encode_png(p['word/media/image1.png'],
                                               flat.reshape(img.shape)))

    # "Good Afternoon" -> 14 payload + 14 envelope = 28 bytes = 112 channels,
    # so the payload lives in channels 18..129. Flip one in the middle.
    s.rejects('a single flipped payload bit is caught by the CRC',
              lambda: dec.extract_text(flip_at(60)), 'checksum')
    s.rejects('a flipped bit in the length header is caught',
              lambda: dec.extract_text(flip_at(3)), 'no hidden text')

    def flip_outside():
        _ch, got = dec.extract_text(flip_at(50_000))
        return got == ASCII, 'untouched pixels elsewhere do not disturb it'
    s.check('a flip outside the payload is harmless', flip_outside)

    def truncate():
        out, _ = enc.embed_bytes(doc, 'B' * 400)
        p = parts(out)
        img = cv2.imdecode(np.frombuffer(p['word/media/image1.png'], np.uint8),
                           cv2.IMREAD_UNCHANGED)
        flat = img.reshape(-1)
        flat[lsbbytes.PAYLOAD_START + 800:] &= 0xFC   # wipe the tail
        return _rebuild(out, 'word/media/image1.png',
                        docxcarrier.encode_png(p['word/media/image1.png'],
                                               flat.reshape(img.shape)))
    s.rejects('a wiped payload tail is caught, not returned as text',
              lambda: dec.extract_text(truncate()), 'checksum')

    def recompressed():
        out, _ = enc.embed_bytes(doc, ASCII)
        p = parts(out)
        img = cv2.imdecode(np.frombuffer(p['word/media/image1.png'], np.uint8),
                           cv2.IMREAD_UNCHANGED)
        ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        back = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
        ok2, png = cv2.imencode('.png', back, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        return _rebuild(out, 'word/media/image1.png', png.tobytes())
    s.rejects('JPEG recompression destroys it loudly, not silently',
              lambda: dec.extract_text(recompressed()), 'no hidden text')

    # ------------------------------------------------------ false positives
    s.section('false positives')
    s.rejects('a clean document reports nothing',
              lambda: dec.extract_text(doc), 'no hidden text')

    def many_clean():
        hits = []
        for seed in range(40):
            clean = F.docx(images=[('i.png', F.png(80, 60, seed=seed))])
            try:
                hits.append(dec.extract_text(clean))
            except SystemExit:
                pass
        return not hits, f'{len(hits)} false positives in 40 clean documents'
    s.check('40 unrelated pictures produce no phantom payload', many_clean)

    def noise_images():
        rng = np.random.default_rng(0)
        hits = 0
        for i in range(40):
            arr = rng.integers(0, 256, (60, 80, 3), dtype=np.uint8)
            try:
                envelope.decode(lsbbytes.extract(arr))
                hits += 1
            except SystemExit:
                pass
        return hits == 0, f'{hits} false positives in 40 pure-noise images'
    s.check('pure noise produces no phantom payload', noise_images)

    # ------------------------------------------------------ legacy payloads
    s.section('backward compatibility')

    def legacy():
        p = parts(doc)
        img = cv2.imdecode(np.frombuffer(p['word/media/image1.png'], np.uint8),
                           cv2.IMREAD_UNCHANGED)
        old = lsbbytes.embed(img, ASCII.encode('utf-8'))   # pre-envelope layout
        blob = _rebuild(doc, 'word/media/image1.png',
                        docxcarrier.encode_png(p['word/media/image1.png'], old))
        channel, text, info = dec.describe(blob)
        return text == ASCII and info['version'] == 0, info['mode']
    s.check('pre-envelope payloads still decode', legacy)

    def envelope_wins():
        """A legacy payload must not shadow a real enveloped one."""
        two = F.docx(images=[('a.png', F.png(80, 60, seed=9)),
                             ('b.png', F.png(300, 220, seed=8))])
        p = parts(two)
        img = cv2.imdecode(np.frombuffer(p['word/media/a.png'], np.uint8),
                           cv2.IMREAD_UNCHANGED)
        legacy_doc = _rebuild(two, 'word/media/a.png',
                              docxcarrier.encode_png(
                                  p['word/media/a.png'],
                                  lsbbytes.embed(img, b'legacy junk')))
        # now put a real enveloped payload in the *other*, larger picture
        blob = envelope.pack('the real one')
        p2 = parts(legacy_doc)
        img2 = cv2.imdecode(np.frombuffer(p2['word/media/b.png'], np.uint8),
                            cv2.IMREAD_UNCHANGED)
        both = _rebuild(legacy_doc, 'word/media/b.png',
                        docxcarrier.encode_png(p2['word/media/b.png'],
                                               lsbbytes.embed(img2, blob)))
        _ch, text, info = dec.describe(both)
        return text == 'the real one', f'{info["mode"]} -> "{text}"'
    s.check('an enveloped payload beats a legacy one elsewhere', envelope_wins)

    # -------------------------------------------------------- PNG variants
    s.section('PNG colour models')

    def skipped(mode):
        d = F.docx(images=[('odd.png', F.png(80, 60, mode=mode))])
        return len(docxcarrier.carriers(d)) == 0, f'{mode} skipped'
    for mode in ('P', 'I;16', 'LA'):
        s.check(f'{mode} PNG is not used as a carrier',
                lambda mode=mode: skipped(mode))

    def rgba_alpha():
        d = F.docx(images=[('a.png', F.png(120, 90, mode='RGBA'))])
        out, channel = enc.embed_bytes(d, ASCII)
        before = cv2.imdecode(np.frombuffer(parts(d)['word/media/a.png'],
                                            np.uint8), cv2.IMREAD_UNCHANGED)
        after = cv2.imdecode(np.frombuffer(parts(out)['word/media/a.png'],
                                           np.uint8), cv2.IMREAD_UNCHANGED)
        _ch, got = dec.extract_text(out)
        alpha_same = np.array_equal(before[:, :, 3], after[:, :, 3])
        return got == ASCII and alpha_same and after.shape[2] == 4, \
            f'alpha preserved={alpha_same}, channels={after.shape[2]}'
    s.check('RGBA carrier keeps its alpha exactly', rgba_alpha)

    def phys_kept():
        d = F.docx(images=[('a.png', F.png(120, 90, dpi=96))])
        out, _ = enc.embed_bytes(d, ASCII)
        src = dict(pngtools.chunks(parts(d)['word/media/a.png']))
        got = dict(pngtools.chunks(parts(out)['word/media/a.png']))
        return got.get(b'pHYs') == src.get(b'pHYs') and b'pHYs' in got, \
            f'pHYs {src.get(b"pHYs")} -> {got.get(b"pHYs")}'
    s.check('pHYs survives, so Word does not resize the picture', phys_kept)

    def maxdiff():
        out, _ = enc.embed_bytes(doc, ASCII)
        a = cv2.imdecode(np.frombuffer(parts(doc)['word/media/image1.png'],
                                       np.uint8), cv2.IMREAD_UNCHANGED).astype(int)
        b = cv2.imdecode(np.frombuffer(parts(out)['word/media/image1.png'],
                                       np.uint8), cv2.IMREAD_UNCHANGED).astype(int)
        d = np.abs(a - b)
        return d.max() <= 3, f'max {int(d.max())} of 255, {int((d > 0).sum())} channels touched'
    s.check('the picture changes by at most 3 levels', maxdiff)

    # ---------------------------------------------------------- text layer
    s.section('text-layer channel (no picture)')
    textonly = F.docx(paragraphs=[F.LOREM * 6, F.LOREM * 4])

    def textlayer_roundtrip():
        out, channel = enc.embed_bytes(textonly, ASCII)
        got_channel, got = dec.extract_text(out)
        return got == ASCII and 'invisible' in channel, channel
    s.check('text-only document uses the invisible-character channel',
            textlayer_roundtrip)

    def visible_identical():
        out, _ = enc.embed_bytes(textonly, UNICODE)
        return visible_text(out) == visible_text(textonly), \
            'visible text byte-identical once the marks are stripped'
    s.check('the visible text is unchanged', visible_identical)

    def other_parts():
        out, _ = enc.embed_bytes(textonly, ASCII)
        a, b = parts(textonly), parts(out)
        changed = [n for n in a if a[n] != b.get(n)]
        return changed == ['word/document.xml'], f'changed: {changed}'
    s.check('only word/document.xml changes', other_parts)

    def text_cap():
        xml = parts(textonly)['word/document.xml'].decode('utf-8')
        room = textlayer.capacity(xml) - envelope.OVERHEAD
        out, _ = enc.embed_bytes(textonly, 'C' * room)
        _ch, got = dec.extract_text(out)
        return got == 'C' * room, f'{room} bytes (text is {len(visible_text(textonly))} chars)'
    s.check('text layer fills to exactly its capacity', text_cap)

    def re_embed():
        """A document that has already been through the tool comes back."""
        once, _ = enc.embed_bytes(textonly, 'first payload')
        twice, _ = enc.embed_bytes(once, 'second payload')
        _ch, got = dec.extract_text(twice)
        marks = sum(parts(twice)['word/document.xml'].decode('utf-8').count(c)
                    for c in textlayer.MARKS)
        expected = (len(envelope.pack('second payload'))) * 8 + 32
        return got == 'second payload' and marks == expected, \
            f'{marks} marks (exactly one payload), recovered "{got}"'
    s.check('re-embedding replaces the old marks, not interleaves', re_embed)

    def re_embed_visible():
        once, _ = enc.embed_bytes(textonly, 'first payload')
        twice, _ = enc.embed_bytes(once, 'second payload')
        return visible_text(twice) == visible_text(textonly), \
            'visible text still identical after two passes'
    s.check('two passes leave the visible text untouched', re_embed_visible)

    def picture_preferred():
        """With a usable picture present, the fragile channel is not used."""
        d = F.docx(images=[('i.png', F.png(200, 150))], paragraphs=[F.LOREM * 6])
        _out, channel = enc.embed_bytes(d, ASCII)
        return 'picture' in channel, channel
    s.check('a picture is preferred over the fragile text layer',
            picture_preferred)

    def retype_kills():
        out, _ = enc.embed_bytes(textonly, ASCII)
        stripped = _rebuild(out, 'word/document.xml',
                            visible_text(out).encode('utf-8'))
        return stripped
    s.rejects('retyping the text destroys it loudly',
              lambda: dec.extract_text(retype_kills()), 'no hidden text')

    def no_room():
        tiny = F.docx(paragraphs=['Hi there.'])
        return tiny
    s.rejects('a document with too little text is refused',
              lambda: enc.embed_bytes(no_room(), ASCII), 'too long')

    # -------------------------------------------------------------- guards
    s.section('refused documents')
    s.rejects('password-protected (encrypted OOXML)',
              lambda: enc.embed_bytes(F.docx_encrypted(), ASCII),
              'password-protected')
    s.rejects('digitally signed',
              lambda: enc.embed_bytes(F.docx(images=[('i.png', F.png(80, 60))],
                                             signed=True), ASCII), 'signed')
    s.rejects('enforced editing protection',
              lambda: enc.embed_bytes(F.docx(images=[('i.png', F.png(80, 60))],
                                             protected=True), ASCII),
              'editing protection')
    s.rejects('not a .docx at all',
              lambda: enc.embed_bytes(b'hello world', ASCII), 'not a .docx')
    s.rejects('a ZIP that is not a Word document',
              lambda: enc.embed_bytes(_plain_zip(), ASCII), 'not a Word')
    s.rejects('a corrupt ZIP',
              lambda: enc.embed_bytes(b'PK\x03\x04garbage', ASCII), 'corrupt')

    # ------------------------------------------------------- determinism
    s.section('reproducibility')

    def deterministic():
        a, _ = enc.embed_bytes(doc, ASCII)
        b, _ = enc.embed_bytes(doc, ASCII)
        return a == b, 'two runs produce identical bytes'
    s.check('output is byte-for-byte reproducible', deterministic)

    def timestamps():
        out, _ = enc.embed_bytes(doc, ASCII)
        src = {i.filename: i.date_time
               for i in zipfile.ZipFile(io.BytesIO(doc)).infolist()}
        got = {i.filename: i.date_time
               for i in zipfile.ZipFile(io.BytesIO(out)).infolist()}
        return src == got, 'entry timestamps unchanged (no rewrite trace)'
    s.check('timestamps are carried over', timestamps)

    # ----------------------------------------------- the repo sample file
    s.section('repository sample document')
    sample = os.path.join(HERE, 'sample.docx')
    if os.path.exists(sample):
        with open(sample, 'rb') as f:
            real = f.read()

        def real_roundtrip():
            out, channel = enc.embed_bytes(real, UNICODE)
            _ch, got = dec.extract_text(out)
            grew = (len(out) - len(real)) / 1024
            return got == UNICODE, f'{channel}, {grew:+.0f} KB'
        s.check('sample.docx round trip (512x512 lena carrier)', real_roundtrip)

        def real_valid():
            out, _ = enc.embed_bytes(real, ASCII)
            z = zipfile.ZipFile(io.BytesIO(out))
            return z.testzip() is None and len(z.namelist()) == 5, \
                f'{len(z.namelist())} parts, ZIP CRCs all valid'
        s.check('sample.docx stays a valid package', real_valid)
    else:
        print('  [SKIP] sample.docx not present — run make_sample.py')

    return s.done()


def _rebuild(data, name, payload):
    """Replace one part, keeping every other entry and its metadata."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zin, \
            zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
        for n in zin.namelist():
            zout.writestr(zin.getinfo(n),
                          payload if n == name else zin.read(n))
    return out.getvalue()


def _plain_zip():
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('hello.txt', 'not a document')
    return out.getvalue()


if __name__ == '__main__':
    sys.exit(main())
