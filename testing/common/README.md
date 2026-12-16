# common — shared pieces of the document channels

Imported as a package (`from common import envelope, lsbbytes`) by both
`../LSB2_docx` and `../LSB2_pdf`.

| module | what it is |
|---|---|
| `envelope.py` | the versioned payload envelope — magic, version, flags, length, CRC32, with a legacy fallback |
| `lsbbytes.py` | spatial LSB codec: arbitrary bytes into an 8-bit image, 2 bits per channel |
| `jpegdct.py` | DCT-coefficient codec for baseline JPEG, so a JPEG carrier stays a JPEG |
| `pngtools.py` | PNG chunk inspection and faithful re-encoding |

## The envelope

```
offset  size  field
0       4     MAGIC   b'STGO'
4       1     VERSION 1
5       1     FLAGS   reserved, must be 0
6       4     LENGTH  payload byte count
10      4     CRC32   over VERSION || FLAGS || LENGTH || PAYLOAD
14      n     PAYLOAD UTF-8 text
```

14 bytes of overhead. It sits *inside* whatever framing the channel
already used, so no carrier layout changed and the legacy fallback costs
nothing: a blob that does not start with the magic is simply a
pre-envelope payload, which is exactly how the old format was read.

### Why it exists

The old format stored a bare 32-bit byte count followed by raw UTF-8.
There was no way to distinguish "this carrier holds a payload" from
"these are the low bits of an ordinary picture", so a clean file could
decode to a short run of junk and the only defence was a
control-character guess.

| | legacy | envelope |
|---|---|---|
| false positive on a random blob | roughly 1 in a few hundred | about 2^-64 |
| corruption detected | no | yes, by CRC32 |
| format can evolve | no | version + flags |

The cost is deniability: the magic number makes a payload *easier* to
spot for anyone looking for one. That trade was made on purpose —
a steganography tool that silently returns wrong text is worse than one
that is easy to fingerprint.

## Optional confidentiality

Hiding a message is not the same as protecting it. Pass a password and
the payload is sealed before it is hidden:

```
PAYLOAD = SALT(16) || NONCE(12) || AES-256-GCM(ciphertext || tag)
key = scrypt(password, salt, n=2^14, r=8, p=1, dklen=32)
AAD = MAGIC || VERSION || FLAGS || LENGTH
```

`FLAGS` bit 0 marks it. Cost: **44 bytes** on top of the 14-byte header.
The header is bound in as associated data, so editing the flags or the
length fails the tag instead of quietly changing how the payload is read.

Failure modes stay distinguishable, which matters when something goes
wrong in the field:

| symptom | meaning |
|---|---|
| CRC fails (before any key is derived) | the carrier was modified |
| CRC passes, GCM tag fails | wrong password, or the ciphertext was tampered with |
| flag set, no password given | "this payload is encrypted — supply the password" |

A password supplied for a plaintext payload is simply unused, not an
error.

**What encryption does not hide:** that a payload exists at all. The
magic number stays in the clear and the ciphertext length still leaks
the message length. Password strength is the whole security story —
scrypt at n=2^14 slows guessing, it does not stop it.

### Errors

`StegoError` subclasses `SystemExit` so every existing call site — the
CLIs and the StegoUI request handler, which already treat `SystemExit`
as "show this message to the user" — keeps working untouched.
`NotEnveloped` is the one case callers handle themselves, to fall back
to a legacy read.

## Dependencies

`numpy` and `cv2` as before, plus `pikepdf` for the PDF channel and
`jpeglib` for JPEG carriers. `jpegdct` degrades gracefully: without
`jpeglib` installed it reports that JPEG carriers need it, and the
lossless paths are unaffected.
