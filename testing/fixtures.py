"""Build the documents the test suites run against.

Everything here is generated so the suites are self-contained and
deterministic. Pillow is used only to produce awkward PNG variants
(palette, 16-bit, greyscale, alpha, pHYs) that cv2 cannot write — the
pipelines themselves never import it.

The PDFs are assembled with pikepdf so we control the exact structure
under test: classic xref tables, xref + object streams, indirect
/Length, several images at once, JPEG vs lossless, encrypted, signed.
"""

import io
import struct
import zipfile
import zlib

import numpy as np
import pikepdf
from PIL import Image
from pikepdf import Dictionary, Name

STAMP = (2026, 1, 1, 0, 0, 0)

LOREM = ('This paragraph exists so the document has enough running text for '
         'the fragile invisible-character channel to have somewhere to put '
         'its marks, and so that stripping them can be checked against the '
         'original. ')


# ---------------------------------------------------------------- images ---

def picture(w, h, seed=0):
    """A deterministic, photo-like RGB array (smooth, so JPEG behaves)."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.stack([
        128 + 100 * np.sin(x / max(w, 1) * 6.0 + seed),
        128 + 100 * np.sin(y / max(h, 1) * 5.0 + seed * 2),
        128 + 90 * np.cos((x + y) / max(w + h, 1) * 7.0),
    ], axis=-1)
    img += rng.normal(0, 3, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def png(w, h, mode='RGB', seed=0, dpi=None):
    """PNG bytes in a specific colour model."""
    arr = picture(w, h, seed)
    im = Image.fromarray(arr, 'RGB')
    if mode == 'RGBA':
        alpha = Image.fromarray(
            np.full((h, w), 200, np.uint8).astype(np.uint8), 'L')
        im = im.convert('RGBA')
        im.putalpha(alpha)
    elif mode == 'P':
        im = im.convert('P', palette=Image.ADAPTIVE, colors=64)
    elif mode == 'L':
        im = im.convert('L')
    elif mode == 'LA':
        im = im.convert('LA')
    elif mode == 'I;16':
        im = Image.fromarray((arr[:, :, 0].astype(np.uint16) * 257), 'I;16')
    buf = io.BytesIO()
    kw = {'format': 'PNG'}
    if dpi:
        kw['dpi'] = (dpi, dpi)
    im.save(buf, **kw)
    return buf.getvalue()


def jpeg(w, h, quality=90, seed=0):
    im = Image.fromarray(picture(w, h, seed), 'RGB')
    buf = io.BytesIO()
    im.save(buf, format='JPEG', quality=quality)
    return buf.getvalue()


# ------------------------------------------------------------------ docx ---

CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/'
                 '2006/content-types">'
                 '<Default Extension="rels" ContentType="application/vnd.'
                 'openxmlformats-package.relationships+xml"/>'
                 '<Default Extension="xml" ContentType="application/xml"/>'
                 '<Default Extension="png" ContentType="image/png"/>'
                 '<Default Extension="jpeg" ContentType="image/jpeg"/>'
                 '<Override PartName="/word/document.xml" ContentType='
                 '"application/vnd.openxmlformats-officedocument.'
                 'wordprocessingml.document.main+xml"/>'
                 '{extra}</Types>')

SIG_CTYPE = ('<Override PartName="/_xmlsignatures/sig1.xml" ContentType='
             '"application/vnd.openxmlformats-package.digital-signature-'
             'xmlsignature+xml"/>')

ROOT_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/'
             'package/2006/relationships"><Relationship Id="rId1" Type='
             '"http://schemas.openxmlformats.org/officeDocument/2006/'
             'relationships/officeDocument" Target="word/document.xml"/>'
             '</Relationships>')

SETTINGS_PROTECTED = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:settings xmlns:w="http://schemas.openxmlformats.org/'
    'wordprocessingml/2006/main">'
    '<w:documentProtection w:edit="readOnly" w:enforcement="1" '
    'w:cryptProviderType="rsaAES"/></w:settings>')


def _document_xml(paragraphs, n_images):
    body = ''.join(f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paragraphs)
    for i in range(n_images):
        body += (f'<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" '
                 f'distL="0" distR="0"><wp:extent cx="2000000" cy="1500000"/>'
                 f'<wp:docPr id="{i + 1}" name="Picture {i + 1}"/><a:graphic>'
                 f'<a:graphicData uri="http://schemas.openxmlformats.org/'
                 f'drawingml/2006/picture"><pic:pic><pic:nvPicPr>'
                 f'<pic:cNvPr id="{i + 1}" name="image{i + 1}"/>'
                 f'<pic:cNvPicPr/></pic:nvPicPr><pic:blipFill>'
                 f'<a:blip r:embed="rId{i + 1}"/><a:stretch><a:fillRect/>'
                 f'</a:stretch></pic:blipFill><pic:spPr><a:xfrm>'
                 f'<a:off x="0" y="0"/><a:ext cx="2000000" cy="1500000"/>'
                 f'</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
                 f'</pic:spPr></pic:pic></a:graphicData></a:graphic>'
                 f'</wp:inline></w:drawing></w:r></w:p>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/'
            'wordprocessingml/2006/main" xmlns:r="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/'
            'wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.'
            'org/drawingml/2006/main" xmlns:pic="http://schemas.'
            'openxmlformats.org/drawingml/2006/picture">'
            f'<w:body>{body}<w:sectPr/></w:body></w:document>')


def docx(images=(), paragraphs=None, signed=False, protected=False,
         extra_parts=None):
    """Build a .docx. `images` is [(filename, bytes)]."""
    paragraphs = list(paragraphs or [LOREM * 3, LOREM * 2])
    rels = ''.join(
        f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.'
        f'org/officeDocument/2006/relationships/image" '
        f'Target="media/{name}"/>' for i, (name, _d) in enumerate(images))
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/'
                f'package/2006/relationships">{rels}</Relationships>')

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        def put(name, data):
            info = zipfile.ZipInfo(name, date_time=STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)

        put('[Content_Types].xml',
            CONTENT_TYPES.format(extra=SIG_CTYPE if signed else ''))
        put('_rels/.rels', ROOT_RELS)
        put('word/document.xml', _document_xml(paragraphs, len(images)))
        put('word/_rels/document.xml.rels', doc_rels)
        if protected:
            put('word/settings.xml', SETTINGS_PROTECTED)
        for name, data in images:
            put(f'word/media/{name}', data)
        if signed:
            put('_xmlsignatures/sig1.xml', '<Signature/>')
        for name, data in (extra_parts or {}).items():
            put(name, data)
    return buf.getvalue()


def docx_encrypted():
    """An OLE/CFB container — what Word writes for a password-protected file."""
    return b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 512


# ------------------------------------------------------------------- pdf ---

def _content(images, text):
    ops = [f'BT /F1 12 Tf 72 760 Td ({text}) Tj ET']
    y = 560
    for i, (_kind, _data, w, h) in enumerate(images):
        ops.append(f'q {w} 0 0 {h} 72 {y} cm /Im{i} Do Q')
        y -= h + 20
    return '\n'.join(ops).encode('ascii')


def pdf(images=(), text='Ordinary looking document', object_streams=False,
        encrypt=False, signed=False, pages=1, compress=True):
    """Build a PDF. `images` is [(kind, data, w, h)] with kind flate|jpeg."""
    out = pikepdf.new()
    font = out.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))

    xobjects = {}
    for i, (kind, data, w, h) in enumerate(images):
        st = pikepdf.Stream(out, b'')
        if kind == 'jpeg':
            st.write(data, filter=Name.DCTDecode)
        else:
            st.write(data)                       # qpdf deflates it on save
        st.Type, st.Subtype = Name.XObject, Name.Image
        st.Width, st.Height = w, h
        st.ColorSpace, st.BitsPerComponent = Name.DeviceRGB, 8
        xobjects[f'/Im{i}'] = out.make_indirect(st)

    for p in range(pages):
        page = out.add_blank_page(page_size=(612, 792))
        page.Contents = out.make_indirect(
            pikepdf.Stream(out, _content(images if p == 0 else [],
                                         f'{text} - page {p + 1}')))
        page.Resources = Dictionary(
            Font=Dictionary(F1=font),
            XObject=Dictionary(**{k[1:]: v for k, v in xobjects.items()})
            if p == 0 else Dictionary())

    if signed:
        sig = out.make_indirect(Dictionary(
            Type=Name.Sig, Filter=Name.Adobe_PPKLite,
            SubFilter=Name('/adbe.pkcs7.detached'), ByteRange=[0, 0, 0, 0]))
        field = out.make_indirect(Dictionary(
            FT=Name.Sig, T='Signature1', V=sig, Type=Name.Annot,
            Subtype=Name.Widget, Rect=[0, 0, 0, 0]))
        out.Root.AcroForm = Dictionary(SigFlags=3, Fields=[field])

    buf = io.BytesIO()
    kw = {'compress_streams': compress}
    if object_streams:
        kw.update(object_stream_mode=pikepdf.ObjectStreamMode.generate,
                  min_version='1.5')
    if encrypt:
        kw['encryption'] = pikepdf.Encryption(owner='owner', user='user')
    out.save(buf, **kw)
    return buf.getvalue()


def flate_image(w, h, seed=0):
    return ('flate', picture(w, h, seed).tobytes(), w, h)


def jpeg_image(w, h, quality=90, seed=0):
    return ('jpeg', jpeg(w, h, quality, seed), w, h)


def pdf_indirect_length(w=64, h=48):
    """Hand-built PDF whose image /Length is an indirect reference.

    qpdf resolves this; the old regex reader could not, because it read
    /Length as a literal integer and there is no integer there.
    """
    raw = zlib.compress(picture(w, h, 3).tobytes(), 9)
    objs = {}
    objs[1] = b'<< /Type /Catalog /Pages 2 0 R >>'
    objs[2] = b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>'
    objs[3] = (b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] '
               b'/Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>')
    stream4 = b'q 200 0 0 150 72 560 cm /Im0 Do Q'
    objs[4] = b'<< /Length %d >>\nstream\n' % len(stream4) + stream4 + b'\nendstream'
    objs[5] = (b'<< /Type /XObject /Subtype /Image /Width %d /Height %d '
               b'/ColorSpace /DeviceRGB /BitsPerComponent 8 '
               b'/Filter /FlateDecode /Length 6 0 R >>\nstream\n'
               % (w, h) + raw + b'\nendstream')
    objs[6] = b'%d' % len(raw)

    out = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = {}
    for n in sorted(objs):
        offsets[n] = len(out)
        out += b'%d 0 obj\n' % n + objs[n] + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (max(objs) + 1)
    for n in sorted(objs):
        out += b'%010d 00000 n \n' % offsets[n]
    out += (b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'
            % (max(objs) + 1, xref))
    return bytes(out)
