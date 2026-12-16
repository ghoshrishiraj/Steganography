"""Hide bytes in a Word document's TEXT layer — no picture needed.

Most Word documents contain no images at all, so there are no pixels to
carry an LSB payload. This channel hides the payload in the text itself,
as invisible Unicode format characters woven between existing letters:

    U+2060  WORD JOINER                -> bit 0
    U+FEFF  ZERO WIDTH NO-BREAK SPACE  -> bit 1

Both are genuinely zero-width, and — unlike the more commonly used
ZWSP/ZWNJ — neither carries shaping semantics, so they cannot alter how
Indic or Arabic text renders. On screen and in print the document looks
unchanged.

Framing mirrors the image channel: a 32-bit big-endian byte count then
that many bytes, which in practice hold a common.envelope payload. Marks
are spread evenly through the document's visible characters rather than
dumped in one block, and only ever placed *between* characters of a run,
never at its edges, where an editor is most likely to trim them.

THIS CHANNEL IS FRAGILE — TREAT IT AS SUCH
------------------------------------------
It is a last resort for documents with no usable picture, and it is much
easier to destroy than the picture channel:

  survives   opening, viewing, printing, emailing, copying the file,
             editing text elsewhere in the document, Word's own re-save
             (Word preserves format characters it does not understand)
  destroyed  retyping the carrier text; pasting it as plain text;
             "Clear formatting"; find-and-replace across the text;
             conversion to .txt/.md/.rtf; most HTML and PDF exporters;
             any tool that normalises Unicode (NFKC strips U+FEFF);
             spell-checker driven rewrites of whole sentences
  visible    to anyone who unzips the .docx and reads word/document.xml —
             the marks are plain in the XML, and a Unicode-aware editor
             will show them

Capacity is bounded by the document's own length: one payload bit per
gap between visible characters, so roughly one byte per eight characters
of existing text, minus the header and envelope.
"""

import re

ZERO = '⁠'                 # WORD JOINER               -> bit 0
ONE = '﻿'                  # ZERO WIDTH NO-BREAK SPACE -> bit 1
MARKS = (ZERO, ONE)
HEADER_BITS = 32

TEXT_RUN = re.compile(r'(<w:t(?:\s[^>]*)?>)(.*?)(</w:t>)', re.S)
# An XML entity (&amp;) is one indivisible character — never split it.
TOKEN = re.compile(r'&[^;<>\s]{1,12};|[^&]', re.S)


def _runs(xml):
    return list(TEXT_RUN.finditer(xml))


def _slots(xml):
    """Interior positions between visible characters, in document order."""
    out = []
    for ri, m in enumerate(_runs(xml)):
        for ti in range(1, len(TOKEN.findall(m.group(2)))):
            out.append((ri, ti))
    return out


def capacity(xml):
    """How many payload bytes this document's text can carry."""
    return max(0, (len(_slots(strip(xml))) - HEADER_BITS) // 8)


def embed(xml, blob):
    """Weave `blob` (bytes) through the document text. Returns new XML."""
    # Clear any marks already in the document first. Re-embedding has to
    # REPLACE the payload: leaving the old marks in place would interleave
    # two bit streams and destroy both. (Real documents do come back for a
    # second pass — a file that has been through this tool once looks
    # exactly like any other .docx.)
    xml = strip(xml)
    bits = f'{len(blob):032b}' + ''.join(f'{b:08b}' for b in blob)
    marks = ''.join(ZERO if b == '0' else ONE for b in bits)

    slots = _slots(xml)
    if len(marks) > len(slots):
        raise ValueError(f'text too long for this document: its text can hold '
                         f'about {capacity(xml)} bytes')

    step = len(slots) / len(marks)
    placed = {}
    for i, ch in enumerate(marks):
        ri, ti = slots[int(i * step)]
        placed.setdefault(ri, {})[ti] = ch

    out, last = [], 0
    for ri, m in enumerate(_runs(xml)):
        if ri not in placed:
            continue
        out.append(xml[last:m.start()])
        here = placed[ri]
        pieces = []
        for ti, tok in enumerate(TOKEN.findall(m.group(2))):
            if ti in here:
                pieces.append(here[ti])
            pieces.append(tok)
        out.append(m.group(1) + ''.join(pieces) + m.group(3))
        last = m.end()
    out.append(xml[last:])
    return ''.join(out)


def extract(xml):
    """Recover the raw blob. Returns b'' when there is nothing to read."""
    bits = ''.join('0' if ch == ZERO else '1'
                   for m in _runs(xml) for ch in m.group(2) if ch in MARKS)
    if len(bits) < HEADER_BITS:
        return b''
    n = int(bits[:HEADER_BITS], 2)
    end = HEADER_BITS + n * 8
    if n == 0 or len(bits) < end:
        return b''
    return bytes(int(bits[HEADER_BITS + i * 8:HEADER_BITS + (i + 1) * 8], 2)
                 for i in range(n))


def strip(xml):
    """The document with every mark removed — used to prove the text is intact."""
    return xml.replace(ZERO, '').replace(ONE, '')
