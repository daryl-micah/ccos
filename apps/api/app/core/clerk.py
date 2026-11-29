"""Minimal Clerk Backend API client for writes auth.py doesn't need.

Server-side only — writes land in ``publicMetadata``, which Clerk exposes
read-only to the browser SDK and (once added to session-token claims in the
Clerk Dashboard) readable by ``proxy.ts`` without a network round-trip. Never
write gating state to ``unsafeMetadata``; that field is browser-writable and
would let a user self-approve. See PRODUCT.md Decisions Log ("Gated
private-beta onboarding — approval is organization creation").
"""

import time

import httpx

from app.core.config import settings

_BASE_URL = "https://api.clerk.com/v1"


async def set_public_metadata(clerk_user_id: str, metadata: dict) -> None:
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.patch(
            f"{_BASE_URL}/users/{clerk_user_id}/metadata",
            headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            json={"public_metadata": metadata},
        )
        resp.raise_for_status()


async def is_org_member(org_id: str, user_id: str) -> bool:
    """Raises httpx.HTTPError if Clerk is unreachable or errors."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(
            f"{_BASE_URL}/organizations/{org_id}/memberships",
            headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            params={"user_id": user_id, "limit": 1},
        )
        resp.raise_for_status()
    return resp.json().get("total_count", 0) > 0


# org_id -> (fetched_at, {"name", "image_url"}). shortcut: per-process cache,
# fine at this scale; move to a shared cache if Clerk rate limits bite.
_ORG_CACHE: dict[str, tuple[float, dict]] = {}
_ORG_TTL = 600.0


async def get_organization(org_id: str) -> dict | None:
    """Public branding for an org: ``{"name", "image_url"}``; None if Clerk fails."""
    hit = _ORG_CACHE.get(org_id)
    if hit and time.monotonic() - hit[0] < _ORG_TTL:
        return hit[1]
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{_BASE_URL}/organizations/{org_id}",
                headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            )
            resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return None
    org = {"name": data.get("name"), "image_url": data.get("image_url")}
    _ORG_CACHE[org_id] = (time.monotonic(), org)
    return org
