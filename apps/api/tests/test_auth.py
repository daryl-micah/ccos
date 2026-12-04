"""Real Clerk JWT verification + tenant/admin dependencies (no conftest override)."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from jwt.algorithms import RSAAlgorithm

from app.core import auth

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwk(kid="k1"):
    return {**RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True), "kid": kid, "alg": "RS256"}


def _token(claims=None, kid="k1", key=KEY, exp_in=300):
    body = {"sub": "user_1", "exp": int(time.time()) + exp_in, **(claims or {})}
    return jwt.encode(body, key, algorithm="RS256", headers={"kid": kid})


@pytest.fixture
def jwks(monkeypatch):
    """Fake the JWKS endpoint; the returned list counts fetches."""
    calls = []

    async def fake_refresh():
        calls.append(1)
        auth._jwks_cache.clear()
        auth._jwks_cache["k1"] = auth.PyJWK.from_dict(_jwk())
        auth._jwks_fetched_at = time.monotonic()

    monkeypatch.setattr(auth, "_refresh_jwks", fake_refresh)
    monkeypatch.setattr(auth, "_jwks_cache", {})
    monkeypatch.setattr(auth, "_jwks_fetched_at", float("-inf"))
    return calls


async def _status(coro):
    with pytest.raises(HTTPException) as e:
        await coro
    return e.value.status_code


async def test_missing_token(jwks):
    assert await _status(auth.get_current_claims(None)) == 401
    assert await _status(auth.get_current_claims("Basic abc")) == 401


async def test_bad_signature(jwks):
    t = _token(key=OTHER_KEY)
    assert await _status(auth.get_current_claims(f"Bearer {t}")) == 401


async def test_expired(jwks):
    t = _token(exp_in=-10)
    assert await _status(auth.get_current_claims(f"Bearer {t}")) == 401


async def test_no_org_is_403(jwks):
    claims = await auth.get_current_claims(f"Bearer {_token()}")
    assert await _status(auth.get_tenant(claims)) == 403


async def test_org_v2_and_v1_claims(jwks):
    v2 = await auth.get_current_claims(f"Bearer {_token({'o': {'id': 'org_1', 'rol': 'admin'}})}")
    assert await auth.get_tenant(v2) == auth.Tenant("user_1", "org_1", "admin")
    v1 = await auth.get_current_claims(
        f"Bearer {_token({'org_id': 'org_2', 'org_role': 'org:member'})}"
    )
    assert await auth.get_tenant(v1) == auth.Tenant("user_1", "org_2", "org:member")


async def test_require_admin():
    member = auth.Tenant("u", "o", "org:member")
    assert await _status(auth.require_admin(member)) == 403
    for role in ("admin", "org:admin"):
        t = auth.Tenant("u", "o", role)
        assert await auth.require_admin(t) is t


async def test_unknown_kid_refetches_at_most_once_per_window(jwks):
    t = _token(kid="nope")
    for _ in range(2):
        assert await _status(auth.get_current_claims(f"Bearer {t}")) == 401
    assert len(jwks) == 1
