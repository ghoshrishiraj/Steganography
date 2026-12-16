"""Versioned payload envelope shared by every document channel.

The old format stored a bare 32-bit byte count followed by raw UTF-8.
That had no way to tell "this carrier holds a payload" from "these are
just the low bits of an ordinary picture", so a clean file could decode
to a short run of junk and the only defence was a control-character
guess. This envelope fixes that: a magic number makes detection explicit
and a CRC makes corruption loud.

Layout (big-endian, 14 bytes of overhead):

    offset  size  field
    0       4     MAGIC   b'STGO'
    4       1     VERSION 1
    5       1     FLAGS   bit 0 = payload is encrypted; other bits reserved
    6       4     LENGTH  payload byte count
    10      4     CRC32   over VERSION || FLAGS || LENGTH || PAYLOAD
    14      n     PAYLOAD UTF-8 text, or the encrypted block below

Optional confidentiality
------------------------
Steganography hides that a message exists; it does nothing to stop
someone who finds it from reading it. Passing a password encrypts the
payload, so the carrier hides the message and the cipher protects it:

    PAYLOAD = SALT(16) || NONCE(12) || AES-256-GCM(ciphertext || tag)

    key = scrypt(password, salt, n=2^14, r=8, p=1, dklen=32)
    AAD = MAGIC || VERSION || FLAGS || LENGTH

The header is bound in as associated data, so flipping the flags or the
length is caught by the tag rather than silently changing how the
payload is read. Encryption costs 44 bytes on top of the 14-byte header.

The CRC still covers the *encrypted* bytes, which keeps two very
different failures apart: a damaged carrier fails the CRC before any key
is derived ("the carrier was modified"), while an intact carrier that
fails the GCM tag means the password is wrong.

What this does not hide: that a payload is present at all. The magic
number is still in the clear, and the ciphertext length still leaks the
message length.

The envelope sits *inside* whatever the channel already framed, so the
carrier layout does not change at all: an image still stores a 32-bit
length then that many bytes, only now those bytes are an envelope. That
is what makes the legacy fallback free — a blob that does not start with
the magic is simply a pre-envelope payload, which is exactly how the old
format was read.

False-positive probability for a random blob is about 2^-64 (32 magic
bits + 32 CRC bits), versus roughly 1-in-a-few-hundred for the legacy
heuristic.

This hides data; it does not encrypt it. The magic makes a payload
*easier* to spot for anyone looking — that is a deliberate trade of
deniability for reliability. Encrypt the text before embedding if the
content must stay secret.
"""

import hashlib
import os
import struct
import zlib

MAGIC = b'STGO'
VERSION = 1
SUPPORTED = (1,)
OVERHEAD = 14                     # MAGIC + VERSION + FLAGS + LENGTH + CRC32

FLAG_ENCRYPTED = 0x01
KNOWN_FLAGS = FLAG_ENCRYPTED

SALT_BYTES, NONCE_BYTES, TAG_BYTES = 16, 12, 16
ENC_OVERHEAD = SALT_BYTES + NONCE_BYTES + TAG_BYTES        # 44
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1, 'dklen': 32}       # ~16 MB, ~50 ms

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:                                        # pragma: no cover
    AESGCM = None

# Control characters never appear in a real text payload; used only by the
# legacy (pre-envelope) reader, which has no checksum to lean on.
CONTROL_CHARS = {chr(c) for c in range(32)} - {'\n', '\r', '\t'}


class StegoError(SystemExit):
    """A user-facing failure.

    Inherits SystemExit because every caller in this repo — the CLIs and
    the StegoUI request handler — already treats SystemExit as "show this
    message to the user", and those call sites are deliberately untouched.
    """


class NotEnveloped(StegoError):
    """No magic number: either a legacy payload or not a payload at all."""


class WrongPassword(StegoError):
    """The envelope decoded, but the key does not open it."""


def _require_crypto():
    if AESGCM is None:
        raise StegoError('encrypted payloads need the "cryptography" package '
                         '(pip install cryptography)')


def _key(password, salt):
    if not isinstance(password, str) or not password:
        raise StegoError('password must be a non-empty string')
    return hashlib.scrypt(password.encode('utf-8'), salt=salt, **SCRYPT)


def _aad(flags, length):
    return MAGIC + struct.pack('>BBI', VERSION, flags, length)


def overhead(password=None):
    """Bytes of framing a payload will cost, with or without encryption."""
    return OVERHEAD + (ENC_OVERHEAD if password else 0)


def pack(text, password=None, flags=0):
    """UTF-8 text -> envelope bytes. With a password, the payload is sealed."""
    if not isinstance(text, str):
        raise StegoError('payload must be a string')
    payload = text.encode('utf-8')
    if not payload:
        raise StegoError('empty text — nothing to embed')

    if password:
        _require_crypto()
        salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
        flags |= FLAG_ENCRYPTED
        # The length is part of the AAD, so it has to be known before we
        # seal: salt + nonce + ciphertext + tag.
        length = SALT_BYTES + NONCE_BYTES + len(payload) + TAG_BYTES
        sealed = AESGCM(_key(password, salt)).encrypt(
            nonce, payload, _aad(flags, length))
        payload = salt + nonce + sealed

    if len(payload) > 0xFFFFFFFF:
        raise StegoError('payload too large for a 32-bit length field')
    body = struct.pack('>BBI', VERSION, flags, len(payload)) + payload
    return MAGIC + body[:6] + struct.pack('>I', zlib.crc32(body)) + payload


def unpack(blob, password=None):
    """Envelope bytes -> (text, info). Raises NotEnveloped if there is no magic."""
    if len(blob) < OVERHEAD or not blob.startswith(MAGIC):
        raise NotEnveloped('no payload envelope found')
    version, flags, length = struct.unpack('>BBI', blob[4:10])
    crc = struct.unpack('>I', blob[10:14])[0]
    if version not in SUPPORTED:
        raise StegoError(f'payload uses envelope version {version}; this build '
                         f'understands {", ".join(map(str, SUPPORTED))} — '
                         f'upgrade the reader')
    if flags & ~KNOWN_FLAGS:
        raise StegoError(f'payload sets unknown envelope flags (0x{flags:02x})')
    payload = blob[OVERHEAD:OVERHEAD + length]
    if len(payload) != length:
        raise StegoError(f'payload is truncated: header claims {length} bytes, '
                         f'only {len(payload)} survived — the carrier was '
                         f'edited, recompressed or cropped')
    body = struct.pack('>BBI', version, flags, length) + payload
    if zlib.crc32(body) != crc:
        # Checked before any key is derived, so a damaged carrier never
        # looks like a wrong password.
        raise StegoError('payload failed its checksum — the carrier was '
                         'modified after embedding; the text cannot be trusted')

    encrypted = bool(flags & FLAG_ENCRYPTED)
    if encrypted:
        if not password:
            raise StegoError('this payload is encrypted — supply the password '
                             'it was embedded with')
        _require_crypto()
        if length < ENC_OVERHEAD:
            raise StegoError('encrypted payload is too short to be valid')
        salt = payload[:SALT_BYTES]
        nonce = payload[SALT_BYTES:SALT_BYTES + NONCE_BYTES]
        sealed = payload[SALT_BYTES + NONCE_BYTES:]
        try:
            payload = AESGCM(_key(password, salt)).decrypt(
                nonce, sealed, _aad(flags, length))
        except Exception:
            raise WrongPassword('wrong password — the payload did not '
                                'authenticate (or it was tampered with)')
    elif password:
        # Not an error: the carrier simply holds a plaintext payload.
        pass

    try:
        text = payload.decode('utf-8')
    except UnicodeDecodeError:
        raise StegoError('payload passed its checksum but is not valid UTF-8')
    return text, {'version': version, 'flags': flags, 'bytes': length,
                  'encrypted': encrypted,
                  'mode': 'envelope v%d%s' % (version,
                                              ' encrypted' if encrypted else '')}


def unpack_legacy(blob):
    """Pre-envelope payload: bare UTF-8, validated only by heuristic."""
    try:
        text = blob.decode('utf-8')
    except UnicodeDecodeError:
        raise StegoError('no hidden text found — this carrier holds no payload')
    if not text or CONTROL_CHARS & set(text):
        raise StegoError('no hidden text found — this carrier holds no payload')
    return text, {'version': 0, 'flags': 0, 'bytes': len(blob),
                  'encrypted': False, 'mode': 'legacy (no envelope)'}


def decode(blob, password=None):
    """(text, info) — envelope first, pre-envelope payloads as fallback."""
    try:
        return unpack(blob, password)
    except NotEnveloped:
        return unpack_legacy(blob)
