"""Test suite for the PDF channel.

Exercises the structures the old regex rewriter could not handle —
cross-reference streams, object streams, indirect /Length — plus
corruption, false positives, the capacity boundary, PDFs with several
images, and the JPEG DCT carrier.

The text-only channel (synthetic.py) is held to a harder standard than
the rest: it adds an object to the file, so every page is rendered by
two independent engines before and after and compared pixel for pixel.

Run from anywhere:  python testing\\LSB2_pdf\\run_tests.py
"""

import hashlib
import io
import os
import sys
import zlib

import numpy as np
import pikepdf
from pikepdf import Dictionary, Name

HERE = os.path.dirname(os.path.abspath(__file__))
TESTING = os.path.dirname(HERE)
for _p in (TESTING, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import encryption as enc                                  # noqa: E402
import decryption as dec                                  # noqa: E402
import fixtures as F                                      # noqa: E402
import pdfcarrier as pdfc                                 # noqa: E402
import render_check as R                                  # noqa: E402
import synthetic                                          # noqa: E402
from common import envelope, lsbbytes                     # noqa: E402
from harness import Suite                                 # noqa: E402

ASCII = 'Good Afternoon'
UNICODE = 'Round 2 — café ₹500 ☕ 2026-09-20 ok!'


def images_of(data):
    """Sorted digests of every image stream — for spotting what changed."""
    pdf = pikepdf.open(io.BytesIO(data))
    out = []
    for obj in pdf.objects:
        if isinstance(obj, pikepdf.Stream) and \
                obj.get('/Subtype') == pikepdf.Name('/Image'):
            out.append(hashlib.sha256(obj.read_raw_bytes()).hexdigest()[:12])
    return sorted(out)


def page_streams(data):
    pdf = pikepdf.open(io.BytesIO(data))
    return [hashlib.sha256(p.Contents.read_bytes()).hexdigest()[:12]
            for p in pdf.pages]


# ---------------------------------------------- text-only PDFs, built here

def text_only(pages=1, sizes=((612, 792),), rotations=(0,),
              body='Minutes of the meeting'):
    """A PDF with text and no image of any kind — the common real case.

    Built here rather than in fixtures.py so this feature's fixtures stay
    inside LSB2_pdf, and so page size and /Rotate can be varied: those
    are exactly the attributes an added object must not disturb.
    """
    out = pikepdf.new()
    font = out.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for i in range(pages):
        w, h = sizes[i % len(sizes)]
        page = out.add_blank_page(page_size=(w, h))
        page.Contents = out.make_indirect(pikepdf.Stream(
            out, f'BT /F1 12 Tf 60 {h - 60} Td ({body} - page {i + 1}) Tj ET'
                 f'\n0 0 1 RG 4 w 60 {h - 120} m {w - 60} {h - 120} l S'
                 .encode('ascii')))
        page.Resources = Dictionary(Font=Dictionary(F1=font))
        page.obj['/Rotate'] = rotations[i % len(rotations)]
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()


def carrier_names(data):
    """Resource names under which a marked carrier is reachable."""
    pdf = pikepdf.open(io.BytesIO(data))
    names = set()
    for page in pdf.pages:
        res = page.obj.get('/Resources')
        xobjects = res.get('/XObject') if res is not None else None
        if xobjects is None:
            continue
        for key in xobjects.keys():
            if synthetic.is_marked(xobjects[key]):
                names.add(str(key))
    return names


def all_content(data):
    """Every page's content stream concatenated — /Contents may be an array."""
    pdf = pikepdf.open(io.BytesIO(data))
    blob = b''
    for page in pdf.pages:
        contents = page.obj.get('/Contents')
        if contents is None:
            continue
        parts = contents if isinstance(contents, pikepdf.Array) else [contents]
        for part in parts:
            try:
                blob += part.read_bytes() + b'\n'
            except Exception:
                continue
    return blob


def synthetic_count(data):
    return len(synthetic.find(pikepdf.open(io.BytesIO(data))))


def resave(data, times=1):
    """Round-trip through pikepdf the way any other PDF tool would."""
    for _ in range(times):
        pdf = pikepdf.open(io.BytesIO(data))
        buf = io.BytesIO()
        pdf.save(buf)
        data = buf.getvalue()
    return data


def filters_of(data):
    pdf = pikepdf.open(io.BytesIO(data))
    return [str(o.get('/Filter'))
            for o in pdf.objects
            if isinstance(o, pikepdf.Stream)
            and o.get('/Subtype') == pikepdf.Name('/Image')]


def main():
    s = Suite('LSB2_pdf')

    flate_pdf = F.pdf([F.flate_image(200, 150)])
    jpeg_pdf = F.pdf([F.jpeg_image(320, 240)])

    # ---------------------------------------------------------- round trip
    s.section('round trip')
    for label, doc in (('lossless carrier', flate_pdf), ('JPEG carrier', jpeg_pdf)):
        for tag, text in (('ascii', ASCII), ('utf-8', UNICODE)):
            def go(doc=doc, text=text):
                out, carrier = enc.embed_bytes(doc, text)
                got, c2 = dec.extract_text(out)
                return got == text, f'{carrier.kind} {carrier.w}x{carrier.h}'
            s.check(f'{label}, {tag}', go)

    def fmt():
        out, _ = enc.embed_bytes(flate_pdf, ASCII)
        _t, _c, info = dec.describe(out)
        return info['mode'] == 'envelope v1', info['mode']
    s.check('payload uses the versioned envelope', fmt)

    # ------------------------------------------------------ confidentiality
    s.section('optional encryption')
    PW, WRONG = 'correct horse battery staple', 'wrong horse'

    for label, doc in (('lossless', flate_pdf), ('JPEG', jpeg_pdf)):
        def sealed(doc=doc):
            out, carrier = enc.embed_bytes(doc, UNICODE, PW)
            got, _c, info = dec.describe(out, PW)
            return got == UNICODE and info['encrypted'], \
                f'{carrier.kind} {carrier.w}x{carrier.h}, {info["mode"]}'
        s.check(f'encrypted round trip, {label} carrier', sealed)

    def not_in_clear():
        secret = 'SENSITIVE-MARKER-9137'
        out, carrier = enc.embed_bytes(flate_pdf, secret, PW)
        raw = pdfc.extract_blob(out, pdfc.pick(out, 0))
        return secret.encode() not in out and secret.encode() not in raw, \
            'plaintext absent from the file and from the raw carrier blob'
    s.check('the plaintext is not recoverable without the password',
            not_in_clear)

    s.rejects('reading without the password is refused',
              lambda: dec.extract_text(enc.embed_bytes(flate_pdf, ASCII, PW)[0]),
              'encrypted')
    s.rejects('the wrong password is rejected on a lossless carrier',
              lambda: dec.extract_text(
                  enc.embed_bytes(flate_pdf, ASCII, PW)[0], WRONG),
              'wrong password')
    s.rejects('the wrong password is rejected on a JPEG carrier',
              lambda: dec.extract_text(
                  enc.embed_bytes(jpeg_pdf, ASCII, PW)[0], WRONG),
              'wrong password')

    def sealed_jpeg_capacity():
        room = pdfc.carriers(jpeg_pdf)[0].capacity - 44
        out, _ = enc.embed_bytes(jpeg_pdf, 'E' * room, PW)
        got, _c = dec.extract_text(out, PW)
        return got == 'E' * room, f'{room} bytes sealed into a JPEG carrier'
    s.check('an encrypted payload fills a JPEG carrier exactly',
            sealed_jpeg_capacity)

    def sealed_over_capacity():
        """Past the JPEG's room, a sealed payload moves to a new carrier."""
        text = 'E' * (pdfc.carriers(jpeg_pdf)[0].capacity - 43)
        out, carrier = enc.embed_bytes(jpeg_pdf, text, PW)
        got, _c = dec.extract_text(out, PW)
        return got == text and carrier.synthetic, \
            f'one byte past the JPEG, moved to {carrier.w}x{carrier.h}'
    s.check('an encrypted payload over capacity gets a carrier',
            sealed_over_capacity)

    def plaintext_with_password():
        out, _ = enc.embed_bytes(flate_pdf, ASCII)
        got, _c, info = dec.describe(out, PW)
        return got == ASCII and not info['encrypted'], info['mode']
    s.check('a password on a plaintext payload is harmless',
            plaintext_with_password)

    # ---------------------------------------------------- JPEG stays JPEG
    s.section('JPEG carrier is edited in the DCT domain')

    def stays_jpeg():
        out, carrier = enc.embed_bytes(jpeg_pdf, ASCII)
        return filters_of(out) == ['/DCTDecode'], \
            f'filters {filters_of(jpeg_pdf)} -> {filters_of(out)}'
    s.check('the image is still a DCTDecode stream', stays_jpeg)

    def size_delta():
        out, _ = enc.embed_bytes(jpeg_pdf, ASCII)
        grew = len(out) - len(jpeg_pdf)
        return abs(grew) < len(jpeg_pdf) * 0.10, \
            f'{len(jpeg_pdf)} -> {len(out)} bytes ({grew:+d})'
    s.check('the file does not balloon (no Flate conversion)', size_delta)

    def visual():
        out, carrier = enc.embed_bytes(jpeg_pdf, ASCII)
        a = pdfc.read_pixels(jpeg_pdf, pdfc.pick(jpeg_pdf, 0)).astype(int)
        b = pdfc.read_pixels(out, pdfc.pick(out, 0)).astype(int)
        d = np.abs(a - b)
        return d.mean() < 1.0, f'max {int(d.max())}, mean {d.mean():.3f}'
    s.check('the picture stays visually the same', visual)

    def flate_maxdiff():
        out, _ = enc.embed_bytes(flate_pdf, ASCII)
        a = pdfc.read_pixels(flate_pdf, pdfc.pick(flate_pdf, 0)).astype(int)
        b = pdfc.read_pixels(out, pdfc.pick(out, 0)).astype(int)
        d = np.abs(a - b)
        return d.max() <= 3, f'max {int(d.max())} of 255'
    s.check('a lossless carrier moves by at most 3 levels', flate_maxdiff)

    # ------------------------------------------------------ multi-carrier
    s.section('multiple images')
    multi = F.pdf([F.flate_image(300, 220, seed=1), F.flate_image(60, 40, seed=2),
                   F.flate_image(120, 90, seed=3)])

    def smallest():
        _out, carrier = enc.embed_bytes(multi, ASCII)
        return (carrier.w, carrier.h) == (60, 40), f'{carrier.w}x{carrier.h}'
    s.check('smallest image with room is used', smallest)

    def spills():
        small = min(pdfc.carriers(multi), key=lambda c: c.pixels)
        text = 'x' * (small.capacity + 1)
        out, carrier = enc.embed_bytes(multi, text)
        got, _c = dec.extract_text(out)
        return got == text and carrier.pixels > small.pixels, \
            f'moved up to {carrier.w}x{carrier.h}'
    s.check('an oversized payload moves to a bigger image', spills)

    def only_one_changes():
        out, _ = enc.embed_bytes(multi, ASCII)
        a, b = images_of(multi), images_of(out)
        same = len(set(a) & set(b))
        return same == len(a) - 1, f'{same} of {len(a)} images untouched'
    s.check('every other image is untouched', only_one_changes)

    def prefers_lossless():
        mixed = F.pdf([F.jpeg_image(64, 48, seed=4), F.flate_image(200, 150, seed=5)])
        _out, carrier = enc.embed_bytes(mixed, ASCII)
        return carrier.kind == 'flate', \
            f'chose {carrier.kind} {carrier.w}x{carrier.h} over the smaller JPEG'
    s.check('a lossless image is preferred over a smaller JPEG',
            prefers_lossless)

    def finds_in_any():
        """The reader must search every image, not just the first."""
        out, carrier = enc.embed_bytes(multi, UNICODE)
        got, found = dec.extract_text(out)
        return got == UNICODE, f'found in obj {found.num} ({found.w}x{found.h})'
    s.check('the reader searches all images', finds_in_any)

    # ------------------------------------------------- document structures
    s.section('PDF structures')

    def structure(name, doc, note):
        def go():
            out, carrier = enc.embed_bytes(doc, ASCII)
            got, _c = dec.extract_text(out)
            pages = len(pikepdf.open(io.BytesIO(out)).pages)
            return got == ASCII, f'{note}, {pages} page(s)'
        s.check(name, go)

    structure('xref stream + object streams',
              F.pdf([F.flate_image(200, 150)], object_streams=True),
              'modern structure')
    structure('indirect /Length', F.pdf_indirect_length(),
              'length is an indirect reference')
    structure('multi-page document', F.pdf([F.flate_image(200, 150)], pages=4),
              'images only on page 1')

    def objstm_preserved():
        doc = F.pdf([F.flate_image(200, 150)], object_streams=True)
        out, _ = enc.embed_bytes(doc, ASCII)
        return b'/ObjStm' in out, 'object streams still present after rewrite'
    s.check('object streams survive the rewrite', objstm_preserved)

    def uncompressed_stays_uncompressed():
        """A producer that stored its images raw must not see them deflated.

        qpdf's default would shrink such a file by ~98% — no data lost, but
        an enormous tell. The carrier is re-encoded the way it was found.
        """
        doc = F.pdf([F.flate_image(300, 220)], compress=False)
        out, _ = enc.embed_bytes(doc, ASCII)
        got, _c = dec.extract_text(out)
        drift = abs(len(out) - len(doc)) / len(doc)
        return got == ASCII and drift < 0.02, \
            f'{len(doc)} -> {len(out)} bytes ({drift * 100:.2f}% drift)'
    s.check('a raw-image PDF keeps its size', uncompressed_stays_uncompressed)

    def compressed_stays_compressed():
        doc = F.pdf([F.flate_image(300, 220)], compress=True)
        out, _ = enc.embed_bytes(doc, ASCII)
        drift = abs(len(out) - len(doc)) / len(doc)
        return drift < 0.05, f'{len(doc)} -> {len(out)} bytes ({drift * 100:.2f}%)'
    s.check('a compressed PDF keeps its size', compressed_stays_compressed)

    def text_preserved():
        doc = F.pdf([F.flate_image(200, 150)], pages=3)
        out, _ = enc.embed_bytes(doc, ASCII)
        return page_streams(doc) == page_streams(out), \
            'every page content stream byte-identical'
    s.check('page content and layout are preserved', text_preserved)

    # ================================================ text-only PDFs ========
    s.section('text-only PDFs: nothing to hide in, so a carrier is added')

    plain_text_pdf = text_only()
    multi_text_pdf = text_only(
        pages=4,
        sizes=((612, 792), (842, 595), (595, 842), (612, 792)),
        rotations=(0, 90, 180, 270))

    def nothing_to_hide_in():
        a, b = pdfc.carriers(plain_text_pdf), pdfc.carriers(multi_text_pdf)
        return not a and not b, 'both fixtures have no usable image at all'
    s.check('the fixtures really do have no image', nothing_to_hide_in)

    for tag, text in (('ascii', ASCII), ('utf-8', UNICODE)):
        def go(text=text):
            out, carrier = enc.embed_bytes(plain_text_pdf, text)
            got, _c, info = dec.describe(out)
            return got == text and carrier.synthetic, \
                f'{carrier.w}x{carrier.h} carrier, {info["mode"]}'
        s.check(f'text-only round trip, {tag}', go)

    def sealed_text_only():
        out, carrier = enc.embed_bytes(plain_text_pdf, UNICODE, PW)
        got, _c, info = dec.describe(out, PW)
        return got == UNICODE and info['encrypted'] and carrier.synthetic, \
            f'{carrier.w}x{carrier.h} carrier, {info["mode"]}'
    s.check('text-only round trip with a password', sealed_text_only)

    s.rejects('text-only: the wrong password is rejected',
              lambda: dec.extract_text(
                  enc.embed_bytes(plain_text_pdf, ASCII, PW)[0], WRONG),
              'wrong password')
    s.rejects('text-only: reading without the password is refused',
              lambda: dec.extract_text(
                  enc.embed_bytes(plain_text_pdf, ASCII, PW)[0]), 'encrypted')

    def multipage_text_only():
        out, carrier = enc.embed_bytes(multi_text_pdf, UNICODE, PW)
        got, _c = dec.extract_text(out, PW)
        return got == UNICODE, f'4 pages, {carrier.w}x{carrier.h} carrier'
    s.check('multi-page text-only document round trips', multipage_text_only)

    def marked_properly():
        out, _ = enc.embed_bytes(plain_text_pdf, ASCII)
        # The Pdf has to stay referenced: its objects read as empty once it
        # is collected, so `synthetic.find(pikepdf.open(...))[0]` silently
        # hands back a dictionary with no keys in it.
        pdf = pikepdf.open(io.BytesIO(out))
        marks = synthetic.find(pdf)
        obj = marks[0]
        ok = (len(marks) == 1
              and str(obj.get('/Filter')) == '/FlateDecode'
              and str(obj.get('/ColorSpace')) == '/DeviceRGB'
              and int(obj.get('/BitsPerComponent')) == 8
              and str(obj.get('/Subtype')) == '/Image')
        return ok, ('one marked /FlateDecode 8-bit /DeviceRGB image XObject')
    s.check('the carrier is a marked lossless 8-bit RGB image', marked_properly)

    def anchored_in_pieceinfo():
        """The carrier must be owned, not orphaned.

        /PieceInfo is the specification's own mechanism for an
        application to keep private data in a PDF (ISO 32000-1 s14.5),
        which is a far stronger claim on the object than "an image
        nothing happens to reference".
        """
        out, _ = enc.embed_bytes(plain_text_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        pieces = pdf.Root.get('/PieceInfo')
        slot = pieces.get(synthetic.APP_NAME) if pieces is not None else None
        if slot is None:
            return False, 'no /PieceInfo entry'
        private = slot.get('/Private')
        return (synthetic.is_marked(private)
                and slot.get('/LastModified') is not None), \
            (f'/PieceInfo {synthetic.APP_NAME} /Private -> the carrier, '
             f'/LastModified present')
    s.check('the carrier is owned by the catalog /PieceInfo',
            anchored_in_pieceinfo)

    def reachable_twice():
        out, _ = enc.embed_bytes(plain_text_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        names = carrier_names(out)
        pieces = pdf.Root.get('/PieceInfo')
        return len(names) == 1 and pieces is not None \
            and synthetic.APP_NAME in pieces, \
            f'resource {sorted(names)[0]} + /PieceInfo {synthetic.APP_NAME}'
    s.check('it is referenced from both /PieceInfo and /Resources',
            reachable_twice)

    # --------------------------------------------- nothing a reader can see
    s.section('the visible page is untouched (rendered, two engines)')
    engines = R.available()
    if not all(engines.values()):
        print(f'  [SKIP] renderer missing: {engines} — install pypdfium2 '
              f'and PyMuPDF to check rendering')
    else:
        def renders(name, src, password=None):
            def go():
                out, _ = enc.embed_bytes(src, UNICODE, password)
                return R.renders_identically(src, out)
            s.check(name, go)

        renders('one page renders pixel-for-pixel identically', plain_text_pdf)
        renders('4 pages, mixed sizes and rotations, identical',
                multi_text_pdf)
        renders('an encrypted payload changes nothing either',
                multi_text_pdf, PW)

        def real_image_does_change():
            """The contrast that makes the claim above worth something.

            A real-image carrier edits pixels a reader is looking at. The
            change is small — at most 3 levels of 255 — but it is there,
            and a pixel comparison sees it. Only the synthetic carrier is
            genuinely invisible, because it is never drawn.
            """
            out, _ = enc.embed_bytes(flate_pdf, UNICODE)
            a = R.pdfium_pages(flate_pdf)[0].astype(int)
            b = R.pdfium_pages(out)[0].astype(int)
            d = np.abs(a - b)
            return d.max() > 0, (f'max subpixel change {int(d.max())}, '
                                 f'{int((d > 0).sum()):,} subpixels differ')
        s.check('by contrast, a real-image carrier does alter the page',
                real_image_does_change)

        def text_identical():
            out, _ = enc.embed_bytes(multi_text_pdf, UNICODE)
            a, b = R.text(multi_text_pdf), R.text(out)
            return a == b, (f'{len(a)} pages, '
                            f'{sum(len(t) for t in a)} characters, identical')
        s.check('extracted visible text is unchanged', text_identical)

        def geometry_identical():
            out, _ = enc.embed_bytes(multi_text_pdf, UNICODE)
            a, b = R.geometry(multi_text_pdf), R.geometry(out)
            return a == b, '; '.join(f'{w:g}x{h:g}@{r}deg' for w, h, r in a)
        s.check('page count, dimensions and rotations are unchanged',
                geometry_identical)

    def content_untouched():
        out, _ = enc.embed_bytes(multi_text_pdf, UNICODE)
        return page_streams(multi_text_pdf) == page_streams(out), \
            'every page content stream byte-identical'
    s.check('no page content stream is touched', content_untouched)

    def never_painted():
        out, _ = enc.embed_bytes(multi_text_pdf, UNICODE)
        names = carrier_names(out)
        blob = all_content(out)
        painted = [n for n in names
                   if (n.encode('ascii') + b' Do') in blob or
                   (n.encode('ascii') + b'\nDo') in blob]
        return bool(names) and not painted, \
            f'{sorted(names)} in /Resources, never followed by a Do operator'
    s.check('the carrier is never painted by any content stream',
            never_painted)

    # ------------------------------------------------ surviving other tools
    s.section('what the carrier survives, and what it does not')

    def survives_resave():
        out, _ = enc.embed_bytes(plain_text_pdf, UNICODE, PW)
        again = resave(out)
        got, _c = dec.extract_text(again, PW)
        return got == UNICODE and synthetic_count(again) == 1, \
            'save + reopen through pikepdf keeps carrier and payload'
    s.check('saving and reopening through pikepdf preserves the carrier',
            survives_resave)

    def survives_three():
        out, _ = enc.embed_bytes(plain_text_pdf, UNICODE)
        again = resave(out, times=3)
        got, _c = dec.extract_text(again)
        return got == UNICODE, 'three consecutive pikepdf round trips'
    s.check('three pikepdf round trips still read back', survives_three)

    def survives_object_streams():
        out, _ = enc.embed_bytes(plain_text_pdf, UNICODE)
        pdf = pikepdf.open(io.BytesIO(out))
        buf = io.BytesIO()
        pdf.save(buf, object_stream_mode=pikepdf.ObjectStreamMode.generate,
                 min_version='1.5')
        got, _c = dec.extract_text(buf.getvalue())
        return got == UNICODE, 'rewritten into object streams, still readable'
    s.check('a rewrite into object streams keeps it', survives_object_streams)

    def strip_resource_entry(data):
        """Exactly what "remove unused resources" does to it."""
        pdf = pikepdf.open(io.BytesIO(data))
        removed = 0
        for page in pdf.pages:
            res = page.obj.get('/Resources')
            xobjects = res.get('/XObject') if res is not None else None
            if xobjects is None:
                continue
            for key in [str(k) for k in xobjects.keys()]:
                if synthetic.is_marked(xobjects[key]):
                    del xobjects[key]
                    removed += 1
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue(), removed

    def strip_pieceinfo(data):
        """What a sanitiser that discards private application data does."""
        pdf = pikepdf.open(io.BytesIO(data))
        pieces = pdf.Root.get('/PieceInfo')
        removed = 0
        if pieces is not None and synthetic.APP_NAME in pieces:
            del pieces[synthetic.APP_NAME]
            removed = 1
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue(), removed

    def survives_resource_pruning():
        out, _ = enc.embed_bytes(plain_text_pdf, UNICODE)
        stripped, removed = strip_resource_entry(out)
        got, _c = dec.extract_text(stripped)
        return got == UNICODE and removed == 1, \
            '/PieceInfo kept it reachable after the resource entry went'
    s.check('pruning the unused resource entry does not lose it',
            survives_resource_pruning)

    def survives_pieceinfo_stripping():
        out, _ = enc.embed_bytes(plain_text_pdf, UNICODE)
        stripped, removed = strip_pieceinfo(out)
        got, _c = dec.extract_text(stripped)
        return got == UNICODE and removed == 1, \
            'the /Resources entry kept it reachable after /PieceInfo went'
    s.check('stripping the /PieceInfo entry does not lose it either',
            survives_pieceinfo_stripping)

    def fully_stripped():
        out, _ = enc.embed_bytes(plain_text_pdf, UNICODE)
        once, _n = strip_pieceinfo(out)
        twice, _m = strip_resource_entry(once)
        return twice
    s.rejects('losing BOTH references loses the payload, and says so',
              lambda: dec.extract_text(fully_stripped()), 'no hidden text')

    def purge_restores_shape():
        """After a purge the file should look like it did before we touched it."""
        out, _ = enc.embed_bytes(plain_text_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        synthetic.purge(pdf)
        buf = io.BytesIO()
        pdf.save(buf)
        before = pikepdf.open(io.BytesIO(plain_text_pdf))
        after = pikepdf.open(io.BytesIO(buf.getvalue()))
        keys_b = sorted(str(k) for k in before.pages[0].obj['/Resources'].keys())
        keys_a = sorted(str(k) for k in after.pages[0].obj['/Resources'].keys())
        return (keys_a == keys_b
                and '/PieceInfo' not in after.Root
                and '/PieceInfo' not in before.Root), \
            f'/Resources back to {keys_a}, /PieceInfo gone'
    s.check('removing it leaves no /XObject or /PieceInfo behind',
            purge_restores_shape)

    def keeps_foreign_pieceinfo():
        """Another application's /PieceInfo must survive ours coming and going."""
        pdf = pikepdf.open(io.BytesIO(plain_text_pdf))
        pdf.Root['/PieceInfo'] = Dictionary()
        pdf.Root['/PieceInfo']['/OtherApp'] = Dictionary(
            LastModified=pikepdf.String('D:20240101000000Z'),
            Private=Dictionary(Note=pikepdf.String('someone else lives here')))
        buf = io.BytesIO()
        pdf.save(buf)
        source = buf.getvalue()

        out, _c = enc.embed_bytes(source, ASCII)
        after = pikepdf.open(io.BytesIO(out))
        both = ('/OtherApp' in after.Root['/PieceInfo']
                and synthetic.APP_NAME in after.Root['/PieceInfo'])

        cleaned = pikepdf.open(io.BytesIO(out))
        synthetic.purge(cleaned)
        buf2 = io.BytesIO()
        cleaned.save(buf2)
        left = pikepdf.open(io.BytesIO(buf2.getvalue()))
        kept = ('/OtherApp' in left.Root.get('/PieceInfo', Dictionary())
                and synthetic.APP_NAME not in left.Root.get('/PieceInfo',
                                                            Dictionary()))
        return both and kept, 'shared /PieceInfo, ours added then removed cleanly'
    s.check("another application's /PieceInfo is left alone",
            keeps_foreign_pieceinfo)

    # ------------------------------------------------------ carrier sizing
    s.section('carrier sizing and the capacity boundary')

    def sized_to_payload():
        small, cs = enc.embed_bytes(plain_text_pdf, 'hi')
        big, cb = enc.embed_bytes(plain_text_pdf, 'x' * 4000)
        return cs.pixels < cb.pixels and len(small) < len(big), \
            f'{cs.w}x{cs.h} ({len(small)} B file) vs {cb.w}x{cb.h} ({len(big)} B)'
    s.check('the carrier is sized to the payload', sized_to_payload)

    def short_message_cost():
        out, c = enc.embed_bytes(plain_text_pdf, ASCII)
        grew = len(out) - len(plain_text_pdf)
        return grew < 2048, (f'{len(plain_text_pdf)} -> {len(out)} bytes '
                             f'(+{grew}) for {len(ASCII)} bytes in {c.w}x{c.h}')
    s.check('a short message costs under 2 KB of file', short_message_cost)

    def big_payload():
        text = 'L' * 20000
        out, c = enc.embed_bytes(plain_text_pdf, text)
        got, _c = dec.extract_text(out)
        return got == text, (f'20,000 bytes in a {c.w}x{c.h} carrier, '
                             f'file {len(out):,} B')
    s.check('a 20 KB payload round trips', big_payload)

    def boundary():
        """Fill the chosen carrier exactly, then ask for one byte more."""
        _out, c = enc.embed_bytes(plain_text_pdf, 'Z' * 200)
        room = c.capacity
        exact, c_exact = enc.embed_bytes(plain_text_pdf, 'Z' * room)
        over, c_over = enc.embed_bytes(plain_text_pdf, 'Z' * (room + 1))
        ok = (dec.extract_text(exact)[0] == 'Z' * room
              and dec.extract_text(over)[0] == 'Z' * (room + 1)
              and c_exact.pixels == c.pixels
              and c_over.pixels > c.pixels)
        return ok, (f'{room} B fills {c_exact.w}x{c_exact.h} exactly; '
                    f'+1 B grows it to {c_over.w}x{c_over.h}')
    s.check('a payload fills its carrier exactly, then grows it', boundary)

    s.rejects('a payload past the carrier ceiling is refused',
              lambda: synthetic.dimensions(
                  synthetic.capacity_of(synthetic.MAX_SIDE,
                                        synthetic.MAX_SIDE) + 1000),
              'ceiling')

    def too_small_gets_a_carrier():
        """"No usable image" includes "none of them is big enough".

        A 16x16 logo holds 173 bytes. Refusing a 5,000-byte payload
        because the document happens to contain a picture that cannot
        hold it would be an odd rule: the payload has nowhere to go
        either way.
        """
        tiny = F.pdf([F.flate_image(16, 16)])
        text = 'x' * 5000
        out, carrier = enc.embed_bytes(tiny, text)
        got, _c = dec.extract_text(out)
        untouched = len(set(images_of(tiny)) & set(images_of(out)))
        return got == text and carrier.synthetic and untouched == 1, \
            (f'173-byte logo left alone, payload in a new '
             f'{carrier.w}x{carrier.h} carrier')
    s.check('a PDF whose images are all too small gets a carrier too',
            too_small_gets_a_carrier)

    s.rejects('pick() still reports the capacity shortfall on its own',
              lambda: pdfc.pick(F.pdf([F.flate_image(16, 16)]), 5000),
              'too long')

    # -------------------------------------------------- repeated embedding
    s.section('repeated embedding')

    def no_accumulation():
        cur = plain_text_pdf
        counts, sizes = [], []
        for i in range(4):
            cur, _c = enc.embed_bytes(cur, f'revision {i}')
            counts.append(synthetic_count(cur))
            sizes.append(len(cur))
        got, _c = dec.extract_text(cur)
        return got == 'revision 3' and set(counts) == {1}, \
            f'4 embeds, carriers {counts}, file sizes {sizes}'
    s.check('re-embedding replaces the payload and never stacks carriers',
            no_accumulation)

    def real_image_takes_over():
        """A stale synthetic carrier must not outlive a real one."""
        staged, _c = enc.embed_bytes(plain_text_pdf, 'first payload')
        pdf = pikepdf.open(io.BytesIO(staged))
        st = pikepdf.Stream(pdf, b'')
        st.write(F.picture(200, 150, 7).tobytes())
        st.Type, st.Subtype = Name.XObject, Name.Image
        st.Width, st.Height = 200, 150
        st.ColorSpace, st.BitsPerComponent = Name.DeviceRGB, 8
        pdf.pages[0].obj['/Resources']['/XObject']['/Pic'] = pdf.make_indirect(st)
        buf = io.BytesIO()
        pdf.save(buf)

        out, carrier = enc.embed_bytes(buf.getvalue(), 'second payload')
        got, _c = dec.extract_text(out)
        return (got == 'second payload' and not carrier.synthetic
                and synthetic_count(out) == 0), \
            f'moved to the real {carrier.w}x{carrier.h} image, stale one removed'
    s.check('a real image takes over and the synthetic carrier is dropped',
            real_image_takes_over)

    def renders_same_after_repeats():
        cur = plain_text_pdf
        for i in range(3):
            cur, _c = enc.embed_bytes(cur, f'pass {i}')
        return R.renders_identically(plain_text_pdf, cur) \
            if all(R.available().values()) else (True, 'renderer unavailable')
    s.check('three embeds later the pages still render identically',
            renders_same_after_repeats)

    # ------------------------------------ corruption and false positives
    s.section('text-only corruption and false positives')

    def corrupt_synthetic(offset):
        out, _c = enc.embed_bytes(plain_text_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        obj = synthetic.find(pdf)[0]
        raw = bytearray(obj.read_bytes())
        raw[offset] ^= 1
        obj.write(zlib.compress(bytes(raw), 9), filter=Name('/FlateDecode'))
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()

    s.rejects('a flipped payload bit is caught by the CRC',
              lambda: dec.extract_text(corrupt_synthetic(60)), 'checksum')
    s.rejects('a flipped length-header bit is caught',
              lambda: dec.extract_text(corrupt_synthetic(3)), 'no hidden text')
    s.rejects('a clean text-only PDF reports nothing',
              lambda: dec.extract_text(plain_text_pdf), 'no hidden text')

    def clean_text_only_docs():
        hits = 0
        for i in range(12):
            doc = text_only(pages=2, body=f'Quarterly report {i}')
            try:
                dec.extract_text(doc)
                hits += 1
            except SystemExit:
                pass
        return hits == 0, f'{hits} false positives across 12 documents'
    s.check('clean text-only documents produce no phantom payload',
            clean_text_only_docs)

    def legacy_in_synthetic():
        """A pre-envelope payload sitting in a synthesised carrier."""
        out, _c = enc.embed_bytes(plain_text_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        obj = synthetic.find(pdf)[0]
        raw = np.frombuffer(obj.read_bytes(), np.uint8)
        obj.write(zlib.compress(
            lsbbytes.embed(raw, ASCII.encode('utf-8')).tobytes(), 9),
            filter=Name('/FlateDecode'))
        buf = io.BytesIO()
        pdf.save(buf)
        text, _c2, info = dec.describe(buf.getvalue())
        return text == ASCII and info['version'] == 0, info['mode']
    s.check('a pre-envelope payload in a synthesised carrier still decodes',
            legacy_in_synthetic)

    # ------------------------------------------------- guards, text-only
    s.section('refused text-only documents')
    s.rejects('a signed text-only PDF is refused, not given a carrier',
              lambda: enc.embed_bytes(F.pdf([], signed=True), ASCII), 'signed')
    s.rejects('an encrypted text-only PDF is refused',
              lambda: enc.embed_bytes(F.pdf([], encrypt=True), ASCII),
              'password-protected')

    def deterministic_synthetic():
        a, _c = enc.embed_bytes(plain_text_pdf, ASCII)
        b, _c2 = enc.embed_bytes(plain_text_pdf, ASCII)
        return a == b, 'two runs produce identical bytes'
    s.check('the synthesised carrier is byte-for-byte reproducible',
            deterministic_synthetic)

    # ----------------------------------------------------- exact capacity
    s.section('exact capacity')
    cap_pdf = F.pdf([F.flate_image(64, 48)])
    cap = pdfc.carriers(cap_pdf)[0].capacity

    def exact():
        text = 'A' * cap
        out, _ = enc.embed_bytes(cap_pdf, text)
        got, _c = dec.extract_text(out)
        return got == text, f'{cap} bytes embedded and recovered'
    s.check('exactly at capacity succeeds', exact)

    def one_over_moves():
        text = 'A' * (cap + 1)
        out, carrier = enc.embed_bytes(cap_pdf, text)
        got, _c = dec.extract_text(out)
        return got == text and carrier.synthetic, \
            f'{cap + 1} bytes moved to a {carrier.w}x{carrier.h} carrier'
    s.check('one byte over capacity moves to a synthetic carrier',
            one_over_moves)

    def jpeg_cap():
        doc = F.pdf([F.jpeg_image(320, 240)])
        room = pdfc.carriers(doc)[0].capacity
        out, _ = enc.embed_bytes(doc, 'B' * room)
        got, _c = dec.extract_text(out)
        return got == 'B' * room, f'JPEG capacity {room} bytes, filled exactly'
    s.check('JPEG carrier fills to exactly its capacity', jpeg_cap)

    def one_over_jpeg_moves():
        text = 'B' * (pdfc.carriers(jpeg_pdf)[0].capacity + 1)
        out, carrier = enc.embed_bytes(jpeg_pdf, text)
        got, _c = dec.extract_text(out)
        jpeg_untouched = images_of(jpeg_pdf)[0] in images_of(out)
        return got == text and carrier.synthetic and jpeg_untouched, \
            f'JPEG left byte-identical, payload in {carrier.w}x{carrier.h}'
    s.check('one byte over a JPEG carrier moves, leaving the JPEG alone',
            one_over_jpeg_moves)

    # ---------------------------------------------------------- corruption
    s.section('corruption')

    def corrupt_flate(offset):
        out, _ = enc.embed_bytes(flate_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        obj = [o for o in pdf.objects if isinstance(o, pikepdf.Stream)
               and o.get('/Subtype') == pikepdf.Name('/Image')][0]
        raw = bytearray(obj.read_bytes())
        raw[offset] ^= 1
        obj.write(bytes(raw))
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()

    s.rejects('a flipped payload bit is caught by the CRC',
              lambda: dec.extract_text(corrupt_flate(60)), 'checksum')
    s.rejects('a flipped length-header bit is caught',
              lambda: dec.extract_text(corrupt_flate(3)), 'no hidden text')

    def corrupt_jpeg():
        out, _ = enc.embed_bytes(jpeg_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        obj = [o for o in pdf.objects if isinstance(o, pikepdf.Stream)
               and o.get('/Subtype') == pikepdf.Name('/Image')][0]
        from common import jpegdct
        blob = bytearray(jpegdct.extract(obj.read_raw_bytes()))
        blob[20] ^= 0xFF
        obj.write(jpegdct.embed(obj.read_raw_bytes(), bytes(blob)),
                  filter=pikepdf.Name('/DCTDecode'))
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()
    s.rejects('a corrupted JPEG payload is caught by the CRC',
              lambda: dec.extract_text(corrupt_jpeg()), 'checksum')

    def recompress_jpeg():
        """What an optimiser does: decode and re-encode the carrier."""
        import cv2
        out, _ = enc.embed_bytes(jpeg_pdf, ASCII)
        pdf = pikepdf.open(io.BytesIO(out))
        obj = [o for o in pdf.objects if isinstance(o, pikepdf.Stream)
               and o.get('/Subtype') == pikepdf.Name('/Image')][0]
        img = cv2.imdecode(np.frombuffer(obj.read_raw_bytes(), np.uint8), 1)
        ok, buf2 = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        obj.write(buf2.tobytes(), filter=pikepdf.Name('/DCTDecode'))
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()
    s.rejects('re-encoding the JPEG destroys it loudly',
              lambda: dec.extract_text(recompress_jpeg()), 'no hidden text')

    # ------------------------------------------------------ false positives
    s.section('false positives')
    s.rejects('a clean lossless PDF reports nothing',
              lambda: dec.extract_text(flate_pdf), 'no hidden text')
    s.rejects('a clean JPEG PDF reports nothing',
              lambda: dec.extract_text(jpeg_pdf), 'no hidden text')

    def many_clean():
        hits = 0
        for seed in range(15):
            doc = F.pdf([F.flate_image(90, 70, seed=seed),
                         F.jpeg_image(120, 90, seed=seed + 100)])
            try:
                dec.extract_text(doc)
                hits += 1
            except SystemExit:
                pass
        return hits == 0, f'{hits} false positives across 30 clean images'
    s.check('30 unrelated images produce no phantom payload', many_clean)

    # ------------------------------------------------------ legacy payloads
    s.section('backward compatibility')

    def legacy():
        carrier = pdfc.carriers(flate_pdf)[0]
        pdf = pikepdf.open(io.BytesIO(flate_pdf))
        obj = pdf.get_object(carrier.objgen[0], carrier.objgen[1])
        raw = np.frombuffer(obj.read_bytes(), np.uint8)
        obj.write(lsbbytes.embed(raw, ASCII.encode('utf-8')).tobytes())
        buf = io.BytesIO()
        pdf.save(buf)
        text, _c, info = dec.describe(buf.getvalue())
        return text == ASCII and info['version'] == 0, info['mode']
    s.check('pre-envelope payloads still decode', legacy)

    # -------------------------------------------------------------- guards
    s.section('refused documents')
    s.rejects('encrypted PDF',
              lambda: enc.embed_bytes(
                  F.pdf([F.flate_image(100, 80)], encrypt=True), ASCII),
              'password-protected')
    s.rejects('digitally signed PDF',
              lambda: enc.embed_bytes(
                  F.pdf([F.flate_image(100, 80)], signed=True), ASCII),
              'signed')
    s.rejects('pick() still refuses a PDF with no usable image',
              lambda: pdfc.pick(F.pdf([]), 0), 'no usable image')
    s.rejects('not a PDF at all',
              lambda: enc.embed_bytes(b'hello world', ASCII),
              'could not read this PDF')
    s.rejects('empty text',
              lambda: enc.embed_bytes(flate_pdf, ''), 'empty')

    def truncated_is_repaired():
        """qpdf reconstructs a damaged file rather than refusing it.

        Before the text-only channel this surfaced as "no usable image",
        because the recovered document had lost its picture. It now gets
        a synthetic carrier instead. The result is a valid PDF that round
        trips — but it is qpdf's repair of the input, not the input.
        """
        damaged = F.pdf([F.flate_image(80, 60)])[:400]
        out, carrier = enc.embed_bytes(damaged, ASCII)
        got, _c = dec.extract_text(out)
        pages = len(pikepdf.open(io.BytesIO(out)).pages)
        return got == ASCII and carrier.synthetic, \
            f'repaired to {pages} page(s), carrier synthesised'
    s.check('a truncated PDF is repaired by qpdf, then carried synthetically',
            truncated_is_repaired)

    def greyscale_skipped():
        """A DeviceGray image is not a carrier — masks live there."""
        pdf = pikepdf.open(io.BytesIO(F.pdf([F.flate_image(100, 80)])))
        obj = [o for o in pdf.objects if isinstance(o, pikepdf.Stream)
               and o.get('/Subtype') == pikepdf.Name('/Image')][0]
        obj.ColorSpace = pikepdf.Name('/DeviceGray')
        buf = io.BytesIO()
        pdf.save(buf)
        return len(pdfc.carriers(buf.getvalue())) == 0, 'greyscale not offered'
    s.check('greyscale images are not used', greyscale_skipped)

    # ------------------------------------------------------- determinism
    s.section('reproducibility')

    def deterministic():
        a, _ = enc.embed_bytes(flate_pdf, ASCII)
        b, _ = enc.embed_bytes(flate_pdf, ASCII)
        return a == b, 'two runs produce identical bytes'
    s.check('output is byte-for-byte reproducible', deterministic)

    # ----------------------------------------------- the repo sample file
    s.section('repository sample document')
    sample = os.path.join(HERE, 'sample.pdf')
    if os.path.exists(sample):
        with open(sample, 'rb') as f:
            real = f.read()

        def real_roundtrip():
            out, carrier = enc.embed_bytes(real, UNICODE)
            got, _c = dec.extract_text(out)
            grew = (len(out) - len(real)) / 1024
            return got == UNICODE, (f'{carrier.w}x{carrier.h} {carrier.kind}, '
                                    f'{grew:+.0f} KB')
        s.check('sample.pdf round trip (512x512 lena carrier)', real_roundtrip)

        def real_valid():
            out, _ = enc.embed_bytes(real, ASCII)
            pdf = pikepdf.open(io.BytesIO(out))
            return len(pdf.pages) == len(pikepdf.open(io.BytesIO(real)).pages), \
                f'{len(pdf.pages)} page(s), opens cleanly'
        s.check('sample.pdf stays a valid PDF', real_valid)
    else:
        print('  [SKIP] sample.pdf not present — run make_sample.py')

    return s.done()


if __name__ == '__main__':
    sys.exit(main())
