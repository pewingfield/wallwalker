"""
Verifies the SSH signature on a release tag, so updates can install on
their own without trusting GitHub.

The publisher signs each release tag with an SSH key that only exists on
their own computer (`git tag -s` with gpg.format=ssh). This install
carries the matching public key(s) in release_signing_keys. An update is
installed automatically only when its tag carries a valid signature from
one of those keys - something a stolen GitHub login or a hijacked repo
can't produce. GitHub's own "Verified" badge is not used: whoever controls
the account can add a key to it.

Ed25519 keys only. The verification is the RFC 8032 reference algorithm in
plain Python (no extra packages), checked against signatures made by
ssh-keygen in the tests.
"""
import base64
import hashlib
import struct
from pathlib import Path

KEYS_FILE = "release_signing_keys"
GIT_NAMESPACE = "git"


class SignatureError(Exception):
    pass


# --- Ed25519 (RFC 8032 section 5.1.7, verification only) --------------------

_p = 2 ** 255 - 19
_q = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _inv(x):
    return pow(x, _p - 2, _p)


def _xrecover(y):
    xx = (y * y - 1) * _inv(_d * y * y + 1)
    x = pow(xx, (_p + 3) // 8, _p)
    if (x * x - xx) % _p != 0:
        x = (x * _I) % _p
    if (x * x - xx) % _p != 0:
        raise SignatureError("not a curve point")
    if x % 2 != 0:
        x = _p - x
    return x


_By = 4 * _inv(5) % _p
_B = (_xrecover(_By), _By, 1, _xrecover(_By) * _By % _p)


def _add(P, Q):
    # Extended homogeneous coordinates (X, Y, Z, T).
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p
    D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q):
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _decode_point(b):
    if len(b) != 32:
        raise SignatureError("bad point length")
    y = int.from_bytes(b, "little") & ((1 << 255) - 1)
    if y >= _p:
        raise SignatureError("bad point")
    x = _xrecover(y)
    if (x & 1) != (b[31] >> 7):
        x = _p - x
    return (x, y, 1, x * y % _p)


def ed25519_verify(public_key, message, signature):
    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        A = _decode_point(public_key)
        R = _decode_point(signature[:32])
    except SignatureError:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _q:
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), "little") % _q
    return _equal(_mul(s, _B), _add(R, _mul(h, A)))


# --- SSH wire format ---------------------------------------------------------

def _read_string(buf, pos):
    if pos + 4 > len(buf):
        raise SignatureError("truncated")
    (n,) = struct.unpack(">I", buf[pos:pos + 4])
    end = pos + 4 + n
    if end > len(buf):
        raise SignatureError("truncated")
    return buf[pos + 4:end], end


def _string(b):
    return struct.pack(">I", len(b)) + b


def parse_public_key(line):
    """"ssh-ed25519 AAAA... comment" -> (raw 32-byte key, the key blob)."""
    parts = line.strip().split()
    if len(parts) < 2 or parts[0] != "ssh-ed25519":
        raise SignatureError("only ssh-ed25519 keys are supported")
    blob = base64.b64decode(parts[1])
    kind, pos = _read_string(blob, 0)
    key, pos = _read_string(blob, pos)
    if kind != b"ssh-ed25519" or len(key) != 32:
        raise SignatureError("malformed ssh-ed25519 key")
    return key, blob


def load_keys(folder):
    """Trusted public keys from release_signing_keys (one per line, # comments)."""
    path = Path(folder) / KEYS_FILE
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    keys = []
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#"):
            try:
                keys.append(parse_public_key(line))
            except Exception:
                continue
    return keys


def split_signed_tag(raw):
    """A raw tag object (as git stores it) -> (payload, armored signature).
    The signature is the trailing -----BEGIN SSH SIGNATURE----- block;
    the payload is everything before it."""
    marker = "-----BEGIN SSH SIGNATURE-----"
    i = raw.find(marker)
    if i < 0:
        raise SignatureError("the tag isn't SSH-signed")
    return raw[:i], raw[i:]


def verify_sshsig(armored, message, trusted_keys, namespace=GIT_NAMESPACE):
    """True if `armored` is an SSHSIG over `message` (bytes) by one of
    trusted_keys ([(raw, blob)]) in `namespace`. Raises SignatureError
    with the reason otherwise."""
    lines = [l.strip() for l in armored.strip().splitlines()]
    if not lines or lines[0] != "-----BEGIN SSH SIGNATURE-----" or lines[-1] != "-----END SSH SIGNATURE-----":
        raise SignatureError("not an SSH signature")
    sig = base64.b64decode("".join(lines[1:-1]))
    if sig[:6] != b"SSHSIG":
        raise SignatureError("bad signature magic")
    (version,) = struct.unpack(">I", sig[6:10])
    if version != 1:
        raise SignatureError(f"unsupported signature version {version}")
    pos = 10
    pubkey_blob, pos = _read_string(sig, pos)
    ns, pos = _read_string(sig, pos)
    reserved, pos = _read_string(sig, pos)
    hash_alg, pos = _read_string(sig, pos)
    sig_blob, pos = _read_string(sig, pos)
    if ns != namespace.encode():
        raise SignatureError(f"signature is for '{ns.decode(errors='replace')}', not '{namespace}'")
    match = next((raw for raw, blob in trusted_keys if blob == pubkey_blob), None)
    if match is None:
        raise SignatureError("signed with a key this install doesn't trust")
    if hash_alg == b"sha512":
        digest = hashlib.sha512(message).digest()
    elif hash_alg == b"sha256":
        digest = hashlib.sha256(message).digest()
    else:
        raise SignatureError(f"unsupported hash {hash_alg!r}")
    alg, p2 = _read_string(sig_blob, 0)
    raw_sig, _ = _read_string(sig_blob, p2)
    if alg != b"ssh-ed25519":
        raise SignatureError("only ssh-ed25519 signatures are supported")
    signed = b"SSHSIG" + _string(namespace.encode()) + _string(reserved) + _string(hash_alg) + _string(digest)
    if not ed25519_verify(match, signed, raw_sig):
        raise SignatureError("the signature doesn't match")
    return True


def parse_tag_payload(payload):
    """The fields of a tag object's header: {"object", "type", "tag", "tagger"}."""
    fields = {}
    for line in payload.split("\n"):
        if not line:
            break
        key, _, value = line.partition(" ")
        fields.setdefault(key, value)
    return fields
