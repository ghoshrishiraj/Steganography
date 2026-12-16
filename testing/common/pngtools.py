"""Minimal PNG chunk surgery — inspect a PNG, and re-encode it faithfully.

Two things the previous prototype got wrong by going straight through
cv2.imdecode/imencode:

1. It could not tell a truecolour PNG from a palette or 16-bit one,
   because cv2 quietly converts them. Re-encoding a palette PNG as
   truecolour changes the colour model and can multiply the file size.
   Reading IHDR directly makes the decision explicit.

2. cv2 drops every ancillary chunk. Losing pHYs changes the picture's
   physical size, so Word re-lays the page out; losing iCCP/sRGB/gAMA
   shifts its colours. Those chunks are carried across verbatim.

Chunk layout: 8-byte signature, then length(4) type(4) data crc(4)
repeated. IHDR is always first.
"""

import struct
import zlib

SIGNATURE = b'\x89PNG\r\n\x1a\n'

# Ancillary chunks worth carrying over: they change how the picture is
# sized or coloured. Chunks tied to the pixel data itself (IDAT, PLTE,
# the obsolete sBIT, and interlace-dependent ones) are regenerated.
PRESERVE = (b'pHYs', b'iCCP', b'sRGB', b'gAMA', b'cHRM', b'tRNS',
            b'iTXt', b'tEXt', b'zTXt', b'eXIf')

COLOR_TYPES = {0: 'grey', 2: 'rgb', 3: 'palette', 4: 'grey+alpha', 6: 'rgba'}


def is_png(data):
    return data[:8] == SIGNATURE


def chunks(data):
    """[(type, payload)] in file order. Raises ValueError on a malformed file."""
    if not is_png(data):
        raise ValueError('not a PNG')
    out, i = [], 8
    while i + 8 <= len(data):
        (n,) = struct.unpack('>I', data[i:i + 4])
        kind = data[i + 4:i + 8]
        if i + 12 + n > len(data):
            raise ValueError('truncated PNG chunk')
        out.append((kind, data[i + 8:i + 8 + n]))
        i += 12 + n
        if kind == b'IEND':
            break
    if not out or out[0][0] != b'IHDR':
        raise ValueError('PNG does not start with IHDR')
    return out


def info(data):
    """Width, height, bit depth, colour type and interlace from IHDR."""
    ihdr = chunks(data)[0][1]
    w, h, depth, ctype, comp, filt, interlace = struct.unpack('>IIBBBBB', ihdr[:13])
    return {'width': w, 'height': h, 'depth': depth, 'color_type': ctype,
            'color': COLOR_TYPES.get(ctype, f'type{ctype}'),
            'interlace': interlace}


def _chunk(kind, payload):
    return (struct.pack('>I', len(payload)) + kind + payload +
            struct.pack('>I', zlib.crc32(kind + payload) & 0xFFFFFFFF))


def reencode_like(original, encoded):
    """Put `original`'s ancillary chunks back into a freshly `encoded` PNG.

    Both arguments are PNG bytes; the result is `encoded`'s pixels with
    the original's sizing/colour metadata restored, inserted straight
    after IHDR (valid for every chunk in PRESERVE given we never accept
    palette images).
    """
    keep = [(k, v) for k, v in chunks(original) if k in PRESERVE]
    if not keep:
        return encoded
    new = chunks(encoded)
    out = [SIGNATURE, _chunk(*new[0])]
    out += [_chunk(k, v) for k, v in keep]
    out += [_chunk(k, v) for k, v in new[1:] if k not in PRESERVE]
    return b''.join(out)
