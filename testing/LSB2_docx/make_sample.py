"""Build sample.docx from scratch (stdlib zipfile only — no python-docx).

A .docx is a ZIP of XML parts. This writes the five minimal parts for a
valid Word document: a heading, a body paragraph, and one embedded PNG
(word/media/image1.png = the lena cover from ../LSB2_image). That image
is the steganographic carrier the sibling scripts operate on.

Run from anywhere:  python testing\\LSB2_docx\\make_sample.py
Writes sample.docx  (this folder)
"""

import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
COVER = os.path.normpath(os.path.join(HERE, '..', 'LSB2_image', 'cover.png'))

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>
"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>
</Relationships>
"""

# 3600000 EMU = ~3.94 inch — displays the 512x512 cover at a sensible size
DOCUMENT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
            xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
            xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
            xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <w:body>
    <w:p><w:r><w:rPr><w:b/><w:sz w:val="32"/></w:rPr><w:t>Steganography sample document</w:t></w:r></w:p>
    <w:p><w:r><w:t>This document carries an ordinary-looking picture below. The picture is the steganographic carrier: its two least significant bits per channel can hold a hidden UTF-8 payload without visibly changing it.</w:t></w:r></w:p>
    <w:p><w:r>
      <w:drawing>
        <wp:inline distT="0" distB="0" distL="0" distR="0">
          <wp:extent cx="3600000" cy="3600000"/>
          <wp:docPr id="1" name="Picture 1"/>
          <a:graphic>
            <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
              <pic:pic>
                <pic:nvPicPr><pic:cNvPr id="1" name="image1.png"/><pic:cNvPicPr/></pic:nvPicPr>
                <pic:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
                <pic:spPr>
                  <a:xfrm><a:off x="0" y="0"/><a:ext cx="3600000" cy="3600000"/></a:xfrm>
                  <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                </pic:spPr>
              </pic:pic>
            </a:graphicData>
          </a:graphic>
        </wp:inline>
      </w:drawing>
    </w:r></w:p>
    <w:sectPr/>
  </w:body>
</w:document>
"""


# Fixed timestamp: ZIP entries otherwise record the current clock, which
# makes the output non-reproducible and stamps every rewrite with its time.
STAMP = (2026, 1, 1, 0, 0, 0)


def entry(name):
    info = zipfile.ZipInfo(name, date_time=STAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def main():
    with open(COVER, 'rb') as f:
        cover_bytes = f.read()
    out = os.path.join(HERE, 'sample.docx')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(entry('[Content_Types].xml'), CONTENT_TYPES)
        z.writestr(entry('_rels/.rels'), ROOT_RELS)
        z.writestr(entry('word/document.xml'), DOCUMENT)
        z.writestr(entry('word/_rels/document.xml.rels'), DOC_RELS)
        z.writestr(entry('word/media/image1.png'), cover_bytes)
    print(f'wrote sample.docx ({os.path.getsize(out)} bytes) '
          f'with carrier word/media/image1.png ({len(cover_bytes)} bytes)')


if __name__ == '__main__':
    main()
