"""Spatial LSB codec: arbitrary bytes in and out of an 8-bit image.

Byte-oriented sibling of ../LSB2_text, and deliberately BIT-IDENTICAL to
it on the wire so that images embedded before the envelope existed still
decode:

    channels 0..15   32-bit big-endian blob length, 2 bits per channel
    channels 16,17   unused (the header is padded out to six whole pixels)
    channels 18..    the blob, four 2-bit symbols per byte, MSB first

../LSB2_text put raw UTF-8 in the blob; we now put an envelope there.
Nothing else moved, which is the whole reason legacy files still read.

Only the 2 low bits of each touched channel change (max error 3 of 255);
every channel past the payload keeps the cover's exact value.
"""

import numpy as np

from .envelope import StegoError

BITS = 2
HEADER_BITS = 32
HEADER_PIXELS = 6                         # payload starts at the seventh pixel
HEADER_SLOTS = HEADER_BITS // BITS        # 16 channel slots
PAYLOAD_START = HEADER_PIXELS * 3         # channel 18
MASK = (1 << BITS) - 1
KEEP = 0xFF & ~MASK                       # 0xFC


def capacity(pixels):
    """How many payload bytes these pixels can hold."""
    return max(0, (int(np.asarray(pixels).size) - PAYLOAD_START) // 4)


def embed(pixels, blob):
    """Return a copy of `pixels` carrying `blob`."""
    arr = np.asarray(pixels)
    if arr.dtype != np.uint8:
        raise StegoError('carrier must be an 8-bit image')
    data = np.frombuffer(blob, dtype=np.uint8)
    if data.size == 0:
        raise StegoError('empty payload — nothing to embed')
    room = capacity(arr)
    if data.size > room:
        raise StegoError(f'payload too long: {data.size} bytes > capacity '
                         f'{room} bytes for this carrier')

    flat = arr.reshape(-1).copy()
    header = np.array([(data.size >> s) & MASK for s in range(30, -2, -2)],
                      dtype=np.uint8)
    flat[:HEADER_SLOTS] = (flat[:HEADER_SLOTS] & KEEP) | header

    symbols = np.stack([(data >> 6) & 3, (data >> 4) & 3,
                        (data >> 2) & 3, data & 3], axis=1).reshape(-1)
    end = PAYLOAD_START + symbols.size
    flat[PAYLOAD_START:end] = (flat[PAYLOAD_START:end] & KEEP) | symbols
    return flat.reshape(arr.shape)


def extract(pixels):
    """Recover the blob. Raises StegoError when the length field is impossible."""
    flat = np.asarray(pixels).reshape(-1)
    if flat.size < PAYLOAD_START:
        raise StegoError('carrier is too small to hold any payload')

    n = 0
    for sym in (flat[:HEADER_SLOTS] & MASK):
        n = (n << BITS) | int(sym)
    if n == 0 or n > capacity(flat):
        # Not a length this carrier could ever have stored, so there is no
        # payload here. Cheap to check and it costs nothing to be sure.
        raise StegoError('no hidden payload found in this carrier')

    quads = (flat[PAYLOAD_START:PAYLOAD_START + n * 4] & MASK).reshape(-1, 4)
    data = ((quads[:, 0] << 6) | (quads[:, 1] << 4) |
            (quads[:, 2] << 2) | quads[:, 3]).astype(np.uint8)
    return data.tobytes()
