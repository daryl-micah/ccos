"""Share-link token and PIN hashing (stdlib only)."""

import hashlib
import hmac
import secrets

# scrypt cost: ~16 MiB, fast enough per request, slow enough to make an
# offline guess of a 4-8 digit PIN cost real work if the DB leaks.
_N, _R, _P = 2**14, 8, 1


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bit


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt_hex), n=_N, r=_R, p=_P)
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)
