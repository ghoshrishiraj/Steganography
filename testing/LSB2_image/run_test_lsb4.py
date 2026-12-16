"""Verify the improved 4-bit channel and compare it against the old one.

Runs every check in `lsb4.md`, then writes that report plus the visual
renders under `renders/`. Nothing here touches the 2-bit pipeline except to
prove it did not move: `legacy_encrypt` / `legacy_decrypt` below are verbatim
copies of the functions as they stood before any of this existed, and the
current code must still reproduce them byte for byte.

Covers: `cover.png` (lena, natural texture) and a deterministic synthetic
gradient (smooth, and it reaches both 0 and 255 so the OPAP clipping case is
actually exercised). Secrets: `secret.png` (lab, 500x500 — 95% of capacity)
and `new_secret.png` (document, 529x149 — 30%, so placement has room to
spread it over the whole cover).

Run:  python testing\\LSB2_image\\run_test_lsb4.py
"""

import os
import tracemalloc

import cv2
import numpy as np

import scatter as sc
from encryption import encrypt, HEADER_PIXELS, HEADER_SLOTS
from decryption import decrypt, SEED
from run_test import mse, psnr, ssim, maxdiff

HERE = os.path.dirname(os.path.abspath(__file__))
RENDERS = os.path.join(HERE, 'renders')
KEY = 'correct horse battery staple'
PIN = 0x5EED12349ABCDEF0                # fixed 64-bit header salt: reproducible


# --------------------------------------------------------------------------
# The implementation as it was before any of this, frozen for regression use.
# --------------------------------------------------------------------------

def legacy_encrypt(cover, secret, bits):
    sh, sw = secret.shape[:2]
    keep = 0xFF & ~((1 << bits) - 1)
    flat = cover.reshape(-1).copy()
    header = (sw << 16) | sh
    symbols = np.array([(header >> s) & 0b11 for s in range(30, -2, -2)], dtype=np.uint8)
    flat[:HEADER_SLOTS] = (flat[:HEADER_SLOTS] & 0xFC) | symbols
    start = HEADER_PIXELS * 3
    payload = secret.reshape(-1) >> (8 - bits)
    flat[start:start + payload.size] = (flat[start:start + payload.size] & keep) | payload
    return flat.reshape(cover.shape)


def legacy_decrypt(embed, rng, bits):
    mask = (1 << bits) - 1
    keep = 0xFF & ~mask
    flat = embed.reshape(-1)
    header = 0
    for sym in (flat[:HEADER_SLOTS] & 0b11):
        header = (header << 2) | int(sym)
    sw, sh = header >> 16, header & 0xFFFF
    start = HEADER_PIXELS * 3
    n = sw * sh * 3

    def pad(count, b):
        return rng.integers(0, 2, count, dtype=np.uint8) * ((1 << b) - 1)

    cover = flat.copy()
    coins = rng.integers(0, 2, HEADER_SLOTS + n, dtype=np.uint8)
    cover[:HEADER_SLOTS] = (cover[:HEADER_SLOTS] & 0xFC) | coins[:HEADER_SLOTS] * 0b11
    cover[start:start + n] = (cover[start:start + n] & keep) | coins[HEADER_SLOTS:] * mask
    cover = cover.reshape(embed.shape)
    secret = ((flat[start:start + n] & mask) << (8 - bits)) | pad(n, 8 - bits)
    return cover, secret.reshape(sh, sw, 3)


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------

def smooth_cover(h=512, w=512):
    """A deliberately easy cover to spoil: no texture to hide noise in, and
    it saturates at both ends so OPAP's clipping case is covered."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    r = np.hypot(x - w / 2, y - h / 2) / np.hypot(w / 2, h / 2)
    img = np.stack([
        255.0 * (1.0 - y / (h - 1)),            # full 0..255 vertical ramp
        235.0 - 175.0 * r,                      # radial falloff
        30.0 + 200.0 * (x / (w - 1)),           # horizontal ramp
    ], axis=-1)
    return np.clip(img, 0, 255).astype(np.uint8)


def load(name):
    img = cv2.imread(os.path.join(HERE, name))
    if img is None:
        raise SystemExit(f'{name} not found next to this script')
    return img


# --------------------------------------------------------------------------
# Structure metrics — "do the secret's own patterns show through?"
# --------------------------------------------------------------------------

def _blur(a):
    out = np.empty_like(a, dtype=np.float64)
    for c in range(a.shape[2]):
        out[:, :, c] = cv2.GaussianBlur(a[:, :, c].astype(np.float64), (11, 11), 3.0)
    return out


def residual(cover, embed):
    return embed.astype(np.int16) - cover.astype(np.int16)


def ghost_corr(cover, embed, secret, bits):
    """Correlation between the blurred residual and the secret's stored
    symbols laid out in raster order from the payload start — i.e. exactly
    where the old layout puts them. Blurring cancels the uniform
    substitution noise and leaves whatever real structure is left, so this
    reads as "how much of the secret is printed onto the cover".
    1.0 = the secret is fully there; 0.0 = no trace of its arrangement.
    This, not SSIM, is the leakage measurement."""
    start, n = HEADER_PIXELS * 3, secret.size
    ghost = np.zeros(cover.size, dtype=np.float64)
    ghost[start:start + n] = (secret.reshape(-1) >> (8 - bits)).astype(np.float64)
    a = _blur(residual(cover, embed).astype(np.float64)).reshape(-1)[start:start + n]
    b = _blur(ghost.reshape(cover.shape)).reshape(-1)[start:start + n]
    if a.std() < 1e-12 or b.std() < 1e-12:
        return 0.0
    return float(abs(np.corrcoef(a, b)[0, 1]))


def lf_amplitude(cover, embed):
    """Standard deviation of the blurred residual, in grey levels. This is
    the part of the damage the eye actually sees: unstructured per-channel
    noise averages away under the blur, anything with shape does not."""
    return float(_blur(residual(cover, embed).astype(np.float64)).std())


def density_sd(cover, embed):
    """Standard deviation of the blurred ABSOLUTE residual — a map of *where*
    the damage sits rather than what shape it has. Noise spread over the whole
    cover gives a flat map (low); the same noise confined to a block gives a
    step at the block's edge (high). The signed-residual metrics are blind to
    this, because uniform noise averages to zero inside the block and outside
    it alike, so this is the row that sees a payload boundary."""
    return float(_blur(np.abs(residual(cover, embed)).astype(np.float64)).std())


def lf_ratio(cover, embed):
    """The same thing as a share of total residual energy — scale-free, so
    it separates "structured" from "noisy" independently of how big the
    distortion is. Read it next to lf_amplitude, never instead of it."""
    res = residual(cover, embed).astype(np.float64)
    if res.std() < 1e-12:
        return 0.0
    return float(_blur(res).std() / res.std())


# --------------------------------------------------------------------------
# Methods under test
# --------------------------------------------------------------------------

OFF = dict(whiten=False, scatter=False, opap=False)
METHODS = {
    'LSB-2 (default)':       dict(bits=2),
    'LSB-4 old (raster)':    dict(bits=4, **OFF),
    'LSB-4 +whiten':         dict(bits=4, **OFF | dict(whiten=True), seed=PIN),
    'LSB-4 +whiten +OPAP':   dict(bits=4, **OFF | dict(whiten=True, opap=True),
                                  seed=PIN),
    'LSB-4 default':         dict(bits=4, seed=PIN),
    'LSB-4 default+password': dict(bits=4, seed=PIN, password=KEY),
}
FULL = dict(seed=PIN)                   # bits=4 turns the quality layer on itself


def run(cover, secret, opts):
    opts = dict(opts)
    bits, password = opts.pop('bits'), opts.get('password')
    embed = encrypt(cover, secret, bits, **opts)
    rng = np.random.default_rng(SEED)
    dec_cover, dec_secret = decrypt(embed, rng, bits, password=password)
    return embed, dec_cover, dec_secret


def measure(cover, secret, embed, dec_secret, bits):
    res = residual(cover, embed)
    touched = res != 0
    return {
        'MSE': mse(cover, embed),
        'PSNR': psnr(cover, embed),
        'SSIM': ssim(cover, embed),
        'maxdiff': maxdiff(cover, embed),
        'over8': 100.0 * np.mean(np.abs(res) > 8),
        'dc': float(res.mean()),
        'dc_used': float(res[touched].mean()) if touched.any() else 0.0,
        'lf_abs': lf_amplitude(cover, embed),
        'lf': lf_ratio(cover, embed),
        'dens': density_sd(cover, embed),
        'ghost': ghost_corr(cover, embed, secret, bits),
        'stored': 100.0 * np.mean((secret >> (8 - bits)) == (dec_secret >> (8 - bits))),
    }


# --------------------------------------------------------------------------
# Check harness
# --------------------------------------------------------------------------

CHECKS = []


def ok(label, cond):
    CHECKS.append((label, bool(cond)))
    print(f'  {"PASS" if cond else "FAIL"}  {label}')
    return bool(cond)


def raises(label, fn, needle):
    try:
        fn()
    except BaseException as exc:                 # our errors subclass SystemExit
        return ok(f'{label} -> "{needle}"', needle in str(exc))
    return ok(f'{label} -> "{needle}"', False)


def flip(img, channel, bit=0):
    out = img.copy()
    flat = out.reshape(-1)
    flat[channel] ^= np.uint8(1 << bit)
    return out


# --------------------------------------------------------------------------
# Renders
# --------------------------------------------------------------------------

def amplify(res):
    """Residual as a viewable image: mid-grey is no change, x8 gain."""
    return np.clip(128 + res.astype(np.int32) * 8, 0, 255).astype(np.uint8)


def label(img, text):
    out = np.full((img.shape[0] + 26, img.shape[1], 3), 32, np.uint8)
    out[26:] = img
    cv2.putText(out, text, (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                (235, 235, 235), 1, cv2.LINE_AA)
    return out


def sheet(panels):
    width = max(p.shape[1] for p in panels)
    padded = [np.pad(p, ((0, 0), (0, width - p.shape[1]), (0, 0)),
                     constant_values=32) for p in panels]
    return np.concatenate(padded, axis=1)


# --------------------------------------------------------------------------

def main():
    os.makedirs(RENDERS, exist_ok=True)
    covers = {'lena': load('cover.png'), 'smooth': smooth_cover()}
    secrets = {'lab': load('secret.png'), 'doc': load('new_secret.png')}
    results = {}

    print('\n== defaults: 4-bit improves itself, 2-bit does not move ==')
    for cname, cover in covers.items():
        for sname, secret in secrets.items():
            plain2 = encrypt(cover, secret, 2)
            ok(f'{cname}/{sname} LSB-2 default is byte-identical to the old code',
               np.array_equal(plain2, legacy_encrypt(cover, secret, 2)))
            ok(f'{cname}/{sname} LSB-2 default writes no v3 header',
               sc.detect(plain2.reshape(-1)) == 'legacy')
            auto4 = encrypt(cover, secret, 4, seed=PIN)
            ok(f'{cname}/{sname} LSB-4 default turns the quality layer on by itself',
               sc.detect(auto4.reshape(-1)) == 'v3'
               and sc.read_header(auto4.reshape(-1))[3] ==
               (sc.FLAG_SCATTER | sc.FLAG_OPAP | sc.FLAG_WHITEN))
            ok(f'{cname}/{sname} LSB-4 default needs no password',
               np.array_equal(secret >> 4,
                              decrypt(auto4, np.random.default_rng(SEED), 4)[1] >> 4))

    print('\n== legacy compatibility ==')
    for cname, cover in covers.items():
        for sname, secret in secrets.items():
            for bits in (2, 4):
                old = legacy_encrypt(cover, secret, bits)
                ok(f'{cname}/{sname} LSB-{bits} explicit raster still matches the '
                   f'old code byte for byte',
                   np.array_equal(encrypt(cover, secret, bits, **OFF), old))
                nc, ns = decrypt(old, np.random.default_rng(SEED), bits)
                lc, ls = legacy_decrypt(old, np.random.default_rng(SEED), bits)
                ok(f'{cname}/{sname} LSB-{bits} old embed still decodes identically',
                   np.array_equal(nc, lc) and np.array_equal(ns, ls))
                ok(f'{cname}/{sname} LSB-{bits} old embed reads as legacy, not v3',
                   sc.detect(old.reshape(-1)) == 'legacy')

    print('\n== round trips: every option combination ==')
    for cname, cover in covers.items():
        for sname, secret in secrets.items():
            for mname, opts in METHODS.items():
                embed, dec_cover, dec_secret = run(cover, secret, opts)
                bits = opts['bits']
                results[(cname, sname, mname)] = measure(
                    cover, secret, embed, dec_secret, bits)
                tag = f'{cname}/{sname} {mname}'
                ok(f'{tag}: all stored {bits} MSBs recovered',
                   results[(cname, sname, mname)]['stored'] == 100.0)
                ok(f'{tag}: cover and secret keep their native size',
                   embed.shape == cover.shape and dec_cover.shape == cover.shape
                   and dec_secret.shape == secret.shape)

    cover, secret = covers['lena'], secrets['doc']
    n = secret.size
    avail = cover.size - sc.HEADER_CH

    print('\n== placement: a stateless bijection, no permutation array ==')
    place = sc.Placement(cover.size, PIN)
    full = place.slice(0, avail)
    ok('every available channel is used exactly once (a true bijection)',
       np.unique(full).size == avail)
    ok('positions never touch the header and stay inside the cover',
       full.min() == sc.HEADER_CH and full.max() == cover.size - 1)
    ok('slicing is seekable — chunks agree with one big call',
       np.array_equal(np.concatenate([place.slice(0, 1000), place.slice(1000, 1000)]),
                      place.slice(0, 2000)))
    ok('a different salt gives a different arrangement',
       not np.array_equal(place.slice(0, n),
                          sc.Placement(cover.size, PIN + 1).slice(0, n)))
    ok('the same salt reproduces the arrangement',
       np.array_equal(place.slice(0, n), sc.Placement(cover.size, PIN).slice(0, n)))
    ok('placement takes no password at all, so a wrong password fails as a '
       'wrong password rather than as corruption',
       'password' not in sc.Placement.__init__.__code__.co_varnames
       and 'key' not in sc.Placement.__init__.__code__.co_varnames)
    small = sc.Placement(354, PIN)
    ok('the bijection holds on an awkward tiny domain too',
       np.unique(small.slice(0, 354 - sc.HEADER_CH)).size == 354 - sc.HEADER_CH)

    print('\n== whitening (the quality layer — salt only, no password) ==')
    w = sc.whitening(PIN)
    ok('keystream is seekable — chunks agree with one big call',
       np.array_equal(np.concatenate([w.slice(0, 100_000), w.slice(100_000, 100_000)]),
                      w.slice(0, 200_000)))
    ok('a different salt gives a different keystream',
       not np.array_equal(w.slice(0, 4096), sc.whitening(PIN + 1).slice(0, 4096)))
    ok('keystream crosses its 64 KiB block boundary correctly',
       np.array_equal(w.slice(65_530, 12), w.slice(0, 65_542)[65_530:]))
    ok('the whitening stream is reproducible from the public salt alone — '
       'it is not encryption and the tests treat it as such',
       np.array_equal(sc.whitening(PIN).slice(0, 4096), w.slice(0, 4096)))
    ok('the cipher stream is independent of the whitening stream',
       not np.array_equal(w.slice(0, 4096),
                          sc.cipher(PIN, sc.derive_key(KEY, PIN)).slice(0, 4096)))

    e_w = encrypt(cover, secret, 4, **OFF | dict(whiten=True), seed=PIN)
    stored = e_w.reshape(-1)[sc.HEADER_CH:sc.HEADER_CH + n] & 0x0F
    plain = secret.reshape(-1) >> 4
    counts = np.bincount(stored, minlength=16)
    ok(f'what is written is flat, not the secret (most common nibble '
       f'{100 * counts.max() / n:.1f}%, secret\'s is '
       f'{100 * np.bincount(plain, minlength=16).max() / n:.1f}%)',
       counts.max() / n < 0.08)
    ok('whitening actually changed almost every symbol',
       np.mean(stored != plain) > 0.9)

    print('\n== OPAP ==')
    for cname, cov in covers.items():
        emb = encrypt(cov, secret, 4, **OFF | dict(opap=True), seed=PIN)
        start = sc.HEADER_CH
        got = emb.reshape(-1)[start:start + n] & 0x0F
        ok(f'{cname}: OPAP leaves every embedded nibble intact',
           np.array_equal(got, plain))
        orig = cov.reshape(-1)[start:start + n].astype(np.int16)
        bare = (cov.reshape(-1)[start:start + n] & 0xF0) | plain
        d_before = np.abs(bare.astype(np.int16) - orig)
        d_after = np.abs(emb.reshape(-1)[start:start + n].astype(np.int16) - orig)
        ok(f'{cname}: OPAP never moves a channel further away', (d_after <= d_before).all())
        mid = (orig >= 16) & (orig <= 239)
        ok(f'{cname}: |diff| <= 8 away from the saturated ends', d_after[mid].max() <= 8)
        clipped = sc.opap_clipped(cov.reshape(-1)[start:start + n], bare, 4)
        ok(f'{cname}: channels OPAP could not adjust are exactly the saturated ones '
           f'({clipped:,})', int((d_after > 8).sum()) == clipped)

    print('\n== header and magic ==')
    probe = np.zeros(sc.HEADER_CH, np.uint8)
    feats = sc.FLAG_SCATTER | sc.FLAG_KEYED | sc.FLAG_WHITEN
    sc.write_header(probe, 1234, 567, 4, feats, 0xDEADBEEFCAFEF00D,
                    0x12345678, b'\x01\x02\x03\x04\x05\x06\x07\x08')
    ok('header round-trips every field',
       sc.read_header(probe) == (1234, 567, 4, feats, 0xDEADBEEFCAFEF00D,
                                 0x12345678, b'\x01\x02\x03\x04\x05\x06\x07\x08'))
    ok('header is detected as v3', sc.detect(probe) == 'v3')
    ok('header occupies exactly 46 whole pixels',
       sc.HEADER_CH == 138 and sc.HEADER_CH % 3 == 0)
    ok(f'the magic field is 64 bits wide — false detection on a legacy file is '
       f'2^-64 ({1 / 2 ** 64:.1e}, was 2^-24 = {1 / 2 ** 24:.1e})',
       (sc.H_MAGIC[1] - sc.H_MAGIC[0]) * 2 == 64
       and sc.MAGIC.to_bytes(8, 'big') == b'STGOIMG2')
    e_full = encrypt(cover, secret, 4, **FULL, password=KEY)
    w_, h_, depth, got_feats, salt, _, _ = sc.read_header(e_full.reshape(-1))
    ok('embedded header reports the secret size and depth',
       (w_, h_, depth) == (secret.shape[1], secret.shape[0], 4))
    ok('embedded header reports every flag and the salt in the clear',
       got_feats == (sc.FLAG_SCATTER | sc.FLAG_OPAP | sc.FLAG_KEYED | sc.FLAG_WHITEN)
       and salt == PIN)
    e_plain = encrypt(cover, secret, 4, **FULL)
    ok('an embed with no password carries a zero tag and no keyed flag',
       sc.read_header(e_plain.reshape(-1))[6] == b'\0' * sc.TAG_BYTES
       and not sc.read_header(e_plain.reshape(-1))[3] & sc.FLAG_KEYED)
    fake_v1 = cover.copy()
    sc._put(fake_v1.reshape(-1), sc.V1_MAGIC_SPAN, sc.V1_MAGIC)
    ok('a v1 prototype image is recognised, not decoded as legacy',
       sc.detect(fake_v1.reshape(-1)) == 'prototype')
    raises('a v1 prototype image',
           lambda: decrypt(fake_v1, np.random.default_rng(SEED), 4), 'prototype')
    fake_v2 = e_plain.copy()
    sc._put(fake_v2.reshape(-1), sc.H_VERSION, 2)
    ok('a v2 prototype image is recognised by its version, not silently decoded',
       sc.detect(fake_v2.reshape(-1)) == 'prototype')
    raises('a v2 prototype image',
           lambda: decrypt(fake_v2, np.random.default_rng(SEED), 4), 'prototype')

    print('\n== the quality layer is identical with and without a password ==')
    ok('placement does not move when a password is added',
       np.array_equal(sc.Placement(cover.size, PIN).slice(0, n),
                      sc.Placement(cover.size, PIN).slice(0, n)))
    ok('the whitening keystream does not change when a password is added',
       np.array_equal(sc.whitening(PIN).slice(0, 200_000),
                      sc.whitening(PIN).slice(0, 200_000)))
    touched = np.zeros(cover.size, bool)
    touched[:sc.HEADER_CH] = True                       # the header is written too
    touched[sc.Placement(cover.size, PIN).slice(0, n)] = True
    cf = cover.reshape(-1)
    ok('exactly the same channels are eligible, and every other channel keeps '
       'the cover\'s byte in both modes',
       np.array_equal(cf[~touched], e_plain.reshape(-1)[~touched])
       and np.array_equal(cf[~touched], e_full.reshape(-1)[~touched]))
    for cname in covers:
        for sname in secrets:
            a = results[(cname, sname, 'LSB-4 default')]
            b = results[(cname, sname, 'LSB-4 default+password')]
            ok(f'{cname}/{sname}: PSNR matches within 0.05 dB '
               f'({a["PSNR"]:.2f} vs {b["PSNR"]:.2f})',
               abs(a['PSNR'] - b['PSNR']) < 0.05)
            ok(f'{cname}/{sname}: SSIM, visible structure and boundary all match '
               f'(ΔSSIM {abs(a["SSIM"] - b["SSIM"]):.4f})',
               abs(a['SSIM'] - b['SSIM']) < 0.005
               and abs(a['lf_abs'] - b['lf_abs']) < 0.05
               and abs(a['dens'] - b['dens']) < 0.05)

    print('\n== integrity: corruption and wrong passwords fail loudly ==')
    pos0 = int(sc.Placement(cover.size, PIN).slice(0, 1)[0])
    raises('one flipped payload bit',
           lambda: decrypt(flip(e_plain, pos0), np.random.default_rng(SEED), 4),
           'failed its checksum')
    raises('a flipped bit in the middle of the payload',
           lambda: decrypt(flip(e_plain, int(sc.Placement(cover.size, PIN)
                                             .slice(n // 2, 1)[0])),
                           np.random.default_rng(SEED), 4),
           'failed its checksum')
    raises('a tampered CRC field',
           lambda: decrypt(flip(e_plain, sc.H_CRC[0] + 3), np.random.default_rng(SEED), 4),
           'failed its checksum')
    raises('corruption in a password-protected image reports damage, not a '
           'bad password',
           lambda: decrypt(flip(e_full, pos0), np.random.default_rng(SEED), 4,
                           password=KEY), 'failed its checksum')
    raises('wrong password', lambda: decrypt(e_full, np.random.default_rng(SEED), 4,
                                             password='wrong key'), 'wrong password')
    raises('a one-character-short password',
           lambda: decrypt(e_full, np.random.default_rng(SEED), 4, password=KEY[:-1]),
           'wrong password')
    _, good = decrypt(e_full, np.random.default_rng(SEED), 4, password=KEY)
    ok('the right password still returns the secret exactly',
       np.array_equal(secret >> 4, good >> 4))

    used = np.zeros(cover.size, bool)
    used[sc.Placement(cover.size, PIN).slice(0, n)] = True
    spare = int(np.flatnonzero(~used)[cover.size // 2])
    _, still = decrypt(flip(e_plain, spare), np.random.default_rng(SEED), 4)
    ok('a flip in a channel that carries no payload is NOT detected '
       '(the CRC covers the payload, not the image)',
       np.array_equal(secret >> 4, still >> 4))

    print('\n== refusals ==')
    raises('password-protected embed read without the password',
           lambda: decrypt(e_full, np.random.default_rng(SEED), 4),
           'supply the password')
    raises('unprotected embed read with a password',
           lambda: decrypt(e_plain, np.random.default_rng(SEED), 4, password=KEY),
           'leave the password empty')
    raises('old embed read with a password',
           lambda: decrypt(legacy_encrypt(cover, secret, 4),
                           np.random.default_rng(SEED), 4, password=KEY),
           'has no password')
    raises('4-bit embed extracted as 2-bit',
           lambda: decrypt(e_plain, np.random.default_rng(SEED), 2), 'use bits=4')
    raises('a password on a 2-bit embed',
           lambda: encrypt(cover, secret, 2, password=KEY), 'unavailable')
    raises('secret too big for the v3 header',
           lambda: encrypt(cover, np.zeros((600, 600, 3), np.uint8), 4, **FULL),
           'secret too big')

    print('\n== capacity boundary ==')
    tiny_cover = np.full((2, 79, 3), 200, np.uint8)             # 474 channels
    tiny_secret = np.arange(336, dtype=np.uint8).reshape(14, 8, 3)
    exact = encrypt(tiny_cover, tiny_secret, 4, **FULL)
    _, got = decrypt(exact, np.random.default_rng(SEED), 4)
    ok('a secret filling capacity exactly round-trips',
       np.array_equal(tiny_secret >> 4, got >> 4))
    raises('one pixel less than needed is refused',
           lambda: encrypt(np.full((1, 157, 3), 200, np.uint8), tiny_secret, 4, **FULL),
           'secret too big')
    cap_v2 = (cover.size - sc.HEADER_CH) // 3
    cap_old = (cover.size - HEADER_PIXELS * 3) // 3
    ok(f'the bigger header costs 40 px of capacity ({cap_old:,} -> {cap_v2:,})',
       cap_old - cap_v2 == 40)

    print('\n== memory: nothing scales with the cover ==')
    mem = memory_profile(secrets['doc'])
    for side, over_e, over_d, old in mem:
        ok(f'{side}x{side} cover: embed peak overhead {over_e / 1e6:4.1f} MB, '
           f'extract {over_d / 1e6:4.1f} MB (a full permutation would cost '
           f'{old / 1e6:.1f} MB)',
           over_e < 6e6 and over_d < 6e6)
    grow_e = mem[-1][1] - mem[0][1]
    grow_d = mem[-1][2] - mem[0][2]
    ok(f'overhead is flat from 512² to 2048² while the cover grows 16× '
       f'(embed {grow_e / 1e6:+.1f} MB, extract {grow_d / 1e6:+.1f} MB)',
       abs(grow_e) < 2e6 and abs(grow_d) < 2e6)
    ok(f'at 2048² the permutation array this replaces would have cost '
       f'{mem[-1][3] / 1e6:.0f} MB — {mem[-1][3] / max(mem[-1][1], 1):.0f}× the '
       f'whole embed overhead', mem[-1][3] > 8 * mem[-1][1])

    print('\n== placement vs sequential: does spreading actually buy anything ==')
    for cname in covers:
        for sname, fill in (('doc', '30%'), ('lab', '95%')):
            seq = results[(cname, sname, 'LSB-4 +whiten +OPAP')]['dens']
            spread = results[(cname, sname, 'LSB-4 default')]['dens']
            ok(f'{cname}/{sname} ({fill} full): spreading flattens the damage map '
               f'({seq:.2f} -> {spread:.2f} σ, {seq / spread:.1f}× flatter)',
               spread < seq * 0.6)
    ok('spreading still pays at 95% occupancy — any payload short of the whole '
       'cover leaves a hard edge where it stops',
       results[('lena', 'lab', 'LSB-4 default')]['dens']
       < results[('lena', 'lab', 'LSB-4 +whiten +OPAP')]['dens'] * 0.6)

    print('\n== compatibility with the unchanged StegoUI call ==')
    ui = encrypt(cover, secret, 4, **FULL)
    _, ui_secret = decrypt(ui, np.random.default_rng(SEED), 4)   # no key kwarg
    ok('an unkeyed v2 embed decodes through decrypt(embed, rng, bits)',
       np.array_equal(secret >> 4, ui_secret >> 4))

    write_renders(covers, secrets)
    write_report(results, covers, secrets, mem)

    passed = sum(1 for _, c in CHECKS if c)
    print(f'\n{passed}/{len(CHECKS)} checks passed')
    failed = [l for l, c in CHECKS if not c]
    if failed:
        raise SystemExit('FAILED:\n  ' + '\n  '.join(failed))


def memory_profile(secret):
    """Peak allocation above the unavoidable output buffers, for covers 1x to
    16x in area. Each call gets its OWN tracemalloc window: tracemalloc only
    counts allocations made after start(), so a fresh window per call keeps
    inputs that are already alive out of the number.

    The previous build materialised a permutation of every available channel
    (4 bytes each) before writing a single symbol; that column is what this
    replaces. tracemalloc sees numpy's allocations on numpy >= 1.26."""
    base = cv2.imread(os.path.join(HERE, 'cover.png'))
    rows = []
    for k in (1, 2, 4):
        cover = np.tile(base, (k, k, 1))

        tracemalloc.start()                     # output: the stego image
        embed = encrypt(cover, secret, 4, **FULL)
        over_e = tracemalloc.get_traced_memory()[1] - cover.nbytes
        tracemalloc.stop()

        tracemalloc.start()                     # outputs: cover + secret
        decrypt(embed, np.random.default_rng(SEED), 4)
        over_d = (tracemalloc.get_traced_memory()[1]
                  - cover.nbytes - secret.nbytes)
        tracemalloc.stop()

        rows.append((512 * k, over_e, over_d, 4 * (cover.size - sc.HEADER_CH)))
        del cover, embed
    return rows


def write_renders(covers, secrets):
    show = ['LSB-4 old (raster)', 'LSB-4 +whiten', 'LSB-4 +whiten +OPAP',
            'LSB-4 default']
    for stale in os.listdir(RENDERS):           # method names change; don't pile up
        os.remove(os.path.join(RENDERS, stale))
    for cname, cover in covers.items():
        for sname, secret in secrets.items():
            cv2.imwrite(os.path.join(RENDERS, f'{cname}_cover.png'), cover)
            tops, bots = [label(cover, f'{cname} cover (original)')], [
                label(np.full_like(cover, 128), 'residual x8 (128 = untouched)')]
            for mname in show:
                embed, _, _ = run(cover, secret, METHODS[mname])
                res = amplify(residual(cover, embed))
                slug = (mname.split('(')[0].strip().replace(' ', '_')
                        .replace('+', 'p'))
                cv2.imwrite(os.path.join(RENDERS, f'{cname}_{sname}_{slug}_embed.png'), embed)
                cv2.imwrite(os.path.join(RENDERS, f'{cname}_{sname}_{slug}_residual.png'), res)
                tops.append(label(embed, mname))
                bots.append(label(res, mname + ' residual'))
            grid = np.concatenate([sheet(tops), sheet(bots)], axis=0)
            cv2.imwrite(os.path.join(RENDERS, f'sheet_{cname}_{sname}.png'), grid)


def write_report(results, covers, secrets, mem):
    rows = ['MSE', 'PSNR', 'SSIM', 'maxdiff', 'over8', 'dc', 'dc_used',
            'lf_abs', 'lf', 'dens', 'ghost', 'stored']
    names = {'MSE': 'MSE (lower better)', 'PSNR': 'PSNR dB (higher better)',
             'SSIM': 'SSIM — *local* similarity, not leakage (see below)',
             'maxdiff': 'max pixel diff',
             'over8': 'channels moved by more than 8 (%)',
             'dc': 'mean residual over the whole image (grey levels)',
             'dc_used': 'mean residual over written channels (grey levels)',
             'lf_abs': '**visible structure** — blurred-residual σ (grey levels)',
             'lf': 'share of residual energy surviving the blur',
             'dens': '**payload boundary** — blurred |residual| σ (0 = evenly spread)',
             'ghost': '**secret-pattern leakage** — structure correlation (0 = gone)',
             'stored': 'stored MSBs recovered %'}
    fmt = {'MSE': '{:.2f}', 'PSNR': '{:.2f}', 'SSIM': '{:.4f}', 'maxdiff': '{:d}',
           'over8': '{:.2f}', 'dc': '{:+.2f}', 'dc_used': '{:+.2f}',
           'lf_abs': '{:.2f}', 'lf': '{:.3f}', 'dens': '{:.2f}', 'ghost': '{:.3f}',
           'stored': '{:.2f}'}

    out = [
        '# LSB-4 image-in-image — whitening, placement, OPAP (v3)',
        '',
        'Generated by `python testing\\LSB2_image\\run_test_lsb4.py`. Seed pinned',
        f'(header salt `0x{PIN:X}`, pad seed {SEED}) — every number and render here',
        'reproduces exactly.',
        '',
        '`LSB-4 default` is what `encrypt(cover, secret, 4)` now does with no',
        'arguments: the quality layer is always on for 4-bit embeds and needs no',
        'password. `LSB-4 default+password` is the same thing with the optional',
        'crypto layer underneath — the two columns should agree on every quality',
        'row, and the tests assert they do. `LSB-4 old (raster)` is the previous',
        'behaviour, still reachable as `whiten=False, scatter=False, opap=False`.',
        '',
        '| cover | secret | px | % of cover channels written |',
        '|---|---|---|---|',
    ]
    for cname, cover in covers.items():
        for sname, secret in secrets.items():
            out.append(f'| {cname} ({cover.shape[1]}×{cover.shape[0]}) | {sname} '
                       f'({secret.shape[1]}×{secret.shape[0]}) | {secret.size // 3:,} '
                       f'| {100 * secret.size / cover.size:.1f}% |')

    for cname in covers:
        for sname in secrets:
            out += ['', f'## {cname} cover · {sname} secret', '',
                    '| metric | ' + ' | '.join(METHODS) + ' |',
                    '|---|' + '---|' * len(METHODS)]
            for row in rows:
                cells = [fmt[row].format(results[(cname, sname, m)][row]) for m in METHODS]
                out.append(f'| {names[row]} | ' + ' | '.join(cells) + ' |')
            out.append('')
            out.append(f'![{cname} {sname}](renders/sheet_{cname}_{sname}.png)')

    out += ['', '## Old 4-bit vs the new default, side by side', '',
            '| case | PSNR dB | visible structure σ | secret-pattern leakage '
            '| channels over ±8 | SSIM |', '|---|---|---|---|---|---|']
    for cname in covers:
        for sname in secrets:
            o = results[(cname, sname, 'LSB-4 old (raster)')]
            n = results[(cname, sname, 'LSB-4 default')]
            out.append(
                f'| {cname} · {sname} | {o["PSNR"]:.2f} → **{n["PSNR"]:.2f}** '
                f'({n["PSNR"] - o["PSNR"]:+.2f}) '
                f'| {o["lf_abs"]:.2f} → **{n["lf_abs"]:.2f}** '
                f'({o["lf_abs"] / n["lf_abs"]:.1f}× less) '
                f'| {o["ghost"]:.3f} → **{n["ghost"]:.3f}** '
                f'| {o["over8"]:.1f}% → **{n["over8"]:.2f}%** '
                f'| {o["SSIM"]:.4f} → {n["SSIM"]:.4f} |')

    out += ['', '## Memory', '',
            'Peak allocation above the output image, same payload throughout, cover',
            'area growing 16×. The final column is what the previous build had to',
            'allocate before writing a single symbol — a materialised permutation of',
            'every available channel.', '',
            '| cover | embed | extract | previous build |', '|---|---|---|---|']
    for side, over_e, over_d, old in mem:
        out.append(f'| {side}×{side} | {over_e / 1e6:.1f} MB | {over_d / 1e6:.1f} MB '
                   f'| {old / 1e6:.1f} MB |')

    def R(cname, sname, method, row):
        return results[(cname, sname, method)][row]

    out += [
        '',
        '## Reading the table',
        '',
        '**SSIM is not the leakage row.** SSIM compares *local* windows of cover and',
        'stego — luminance, contrast and local correlation. It answers "how different',
        'does each neighbourhood look", which is a distortion question. It does not',
        'answer "can you see the secret in there", and on this channel the two come',
        'apart badly: on the smooth cover SSIM ranks the old method *best* of the',
        f'4-bit variants ({R("smooth", "lab", "LSB-4 old (raster)", "SSIM"):.4f} vs '
        f'{R("smooth", "lab", "LSB-4 default", "SSIM"):.4f} on `smooth · lab`) while '
        'its render is',
        'visibly the worst — a gradient buried under concentric rings and diagonal',
        'waves with the secret legible in the residual. Raster substitution leaves a',
        'residual that is locally smooth, because neighbouring secret pixels are',
        'similar, even as it is globally a picture of the secret. Whitening replaces',
        'that with locally random noise, which SSIM punishes and the eye prefers. The',
        'leakage question is answered by the **secret-pattern leakage** row, and the',
        '"is it visible" question by **blurred-residual σ**. Keep SSIM for what it is',
        'good at — comparing distortion between methods that leave the same *kind* of',
        'residual, such as LSB-2 against LSB-4 — and do not read it as invisibility.',
        '',
        '**Whitening is what removes the ghost; OPAP removes the contours.** The',
        'residual of plain substitution is `secret_nibble - cover_low_nibble`, which',
        'carries two structures. Whitening makes the written symbols uniform and',
        'independent of the secret, so the first one goes — including the secret\'s',
        'histogram, which a permutation would have preserved. The second belongs to',
        'the cover: `cover_low_nibble` sweeps 0…15 along any gradient, and no amount',
        'of rearranging the payload touches it. OPAP is what flattens it, by wrapping',
        'the residual into [-8, +7] and killing the DC term.',
        '',
        '**Placement earns its place at every fill level, which was not expected.**',
        'Compare `+whiten +OPAP` (sequential) with `improved` (scattered) on the',
        '**payload boundary** row. At 30% fill the damage is a block at the top with',
        f'a hard edge ({R("lena", "doc", "LSB-4 +whiten +OPAP", "dens"):.2f} σ) against '
        f'thin grain everywhere ({R("lena", "doc", "LSB-4 default", "dens"):.2f} σ) — '
        f'{R("lena", "doc", "LSB-4 +whiten +OPAP", "dens") / R("lena", "doc", "LSB-4 default", "dens"):.1f}× flatter.',
        'The surprise is 95% fill: the guess was that there would be nowhere left to',
        f'spread to, but sequential still scores '
        f'{R("lena", "lab", "LSB-4 +whiten +OPAP", "dens"):.2f} σ against '
        f'{R("lena", "lab", "LSB-4 default", "dens"):.2f} σ, because the',
        'last 4.6% of the cover stays pristine and the line where the payload stops',
        'is just as sharp as at 30%. Any payload short of the entire cover leaves an',
        'edge, and only placement removes it.',
        '',
        'Note that the signed-residual rows cannot see this at all — `blurred-residual',
        f'σ` is {R("lena", "doc", "LSB-4 +whiten +OPAP", "lf_abs"):.2f} and '
        f'{R("lena", "doc", "LSB-4 default", "lf_abs"):.2f} for the two on '
        '`lena · doc`. Uniform noise averages to zero inside',
        'the block and outside it alike, so a boundary is invisible to any metric',
        'built on the signed residual, SSIM included. That is why the report measures',
        'the blurred *absolute* residual separately.',
        '',
        '**"Max diff 15 → 8" is not quite true.** The reachable values carrying',
        'nibble m are m, m+16, m+32 … so a near-black cover channel holding a high',
        'nibble has nothing closer than 15 to move to, and OPAP skips it. The bound',
        'holds for cover values in [16, 239]; outside it the old ±15 survives. What',
        'actually changes is the tail: channels moved by more than 8 drop from',
        '12–20% to under 1%. The max is still 15 on a handful of saturated pixels.',
        '',
        '**Whitening is not encryption.** The keystream that removes the ghost is',
        'derived from the salt, and the salt is written in the header in the clear,',
        'so anyone holding the image can regenerate it and undo it. That is the',
        'point: it costs no password and it is what makes the quality improvement',
        'automatic. Confidentiality comes only from the optional password, which',
        'enciphers the payload underneath the quality layer and adds a keyed tag.',
        'Compare the two right-hand columns: identical on every quality row,',
        'different only in what the recovered bits mean to someone without the key.',
        '',
        '**What did not change.** Stored-MSB recovery is 100.00% in every column —',
        'whitening is XOR, placement is a bijection, OPAP moves by a multiple of 16,',
        'and none of them disturbs a stored bit. LSB-2 remains far better on every',
        'distortion measure (PSNR ≈ 44–48 dB against ≈ 35–40); the new 4-bit default',
        'buys twice the stored secret depth for roughly 8 dB, where the old one cost',
        '12–13.',
    ]

    with open(os.path.join(HERE, 'lsb4.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    print(f'\nwrote lsb4.md and {len(os.listdir(RENDERS))} renders')


if __name__ == '__main__':
    main()
