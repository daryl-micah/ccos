"""Google Sheets push: per-user OAuth (scope ``drive.file``) and one-tab overwrite sync.

Raw REST over httpx instead of google-api-python-client (heavy, sync). Only the
refresh token is stored (Fernet, ``v1:`` prefix); access tokens are minted per
push and never logged or persisted. A sync clears and rewrites exactly one tab,
so the user's pivots/charts on other tabs survive. See tasks/06 section A.
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from urllib.parse import quote, urlencode

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import GoogleConnection, SheetExport
from app.services.reports import Table

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"
# drive.file is non-sensitive (no Google verification) and only reaches files this app created.
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
SCOPES = f"openid email {DRIVE_SCOPE}"
STATE_TTL_SECONDS = 600
# shortcut: one values.update per push; Google's request body cap (~2MB) hits around
# 20k rows. Our exports are hundreds of rows; chunk the update if this ever trips.
MAX_ROWS = 20_000
MAX_RETRIES = 3
ID_HEADER = "CCOS ID"

# Tests swap in an httpx.MockTransport; None = real network.
transport: httpx.AsyncBaseTransport | None = None
sleep = asyncio.sleep


class NotConnected(Exception):
    """No usable Google grant for this user: they must (re)connect."""


class SheetsError(Exception):
    """Google refused a call; the message is safe to show the user."""


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=20.0, transport=transport)


def _fernet() -> MultiFernet:
    # Comma-separated keys, newest first: encrypts with the first, decrypts with any.
    keys = [k.strip() for k in settings.google_token_key.split(",") if k.strip()]
    return MultiFernet([Fernet(k) for k in keys])


def encrypt_token(token: str) -> str:
    return "v1:" + _fernet().encrypt(token.encode()).decode()


def decrypt_token(blob: str | None) -> str:
    if not blob or not blob.startswith("v1:"):
        raise NotConnected
    try:
        return _fernet().decrypt(blob[3:].encode()).decode()
    except InvalidToken as exc:  # key rotated away / lost: user reconnects
        raise NotConnected from exc


# --- OAuth -------------------------------------------------------------------


def make_state(user_id: str, org_id: str) -> str:
    """Encrypted + timestamped (Fernet) so it can't be forged, read or replayed after 10 min."""
    return _fernet().encrypt(json.dumps({"u": user_id, "o": org_id}).encode()).decode()


def check_state(state: str, user_id: str, org_id: str) -> bool:
    try:
        data = json.loads(_fernet().decrypt(state.encode(), ttl=STATE_TTL_SECONDS))
    except (InvalidToken, ValueError):
        return False
    return data == {"u": user_id, "o": org_id}


def auth_url(user_id: str, org_id: str) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",  # always return a refresh token, even on reconnect
        "state": make_state(user_id, org_id),
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def _call(client: httpx.AsyncClient, method: str, url: str, **kw) -> httpx.Response:
    """Request with backoff on 429, honoring Retry-After (capped at 30s)."""
    for attempt in range(MAX_RETRIES + 1):
        resp = await client.request(method, url, **kw)
        if resp.status_code != 429 or attempt == MAX_RETRIES:
            return resp
        try:
            wait = float(resp.headers.get("retry-after", ""))
        except ValueError:
            wait = 2.0**attempt
        await sleep(min(wait, 30.0))
    raise AssertionError("unreachable")


async def get_connection(db: AsyncSession, org_id: str, user_id: str) -> GoogleConnection | None:
    return await db.scalar(
        select(GoogleConnection).where(
            GoogleConnection.org_id == org_id,
            GoogleConnection.user_id == user_id,
            GoogleConnection.deleted_at.is_(None),
        )
    )


async def connect(db: AsyncSession, org_id: str, user_id: str, code: str) -> GoogleConnection:
    """Exchange the OAuth code and store (only) the encrypted refresh token."""
    async with _client() as c:
        resp = await _call(
            c,
            "POST",
            TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    if resp.status_code != 200:
        raise SheetsError("Google sign-in failed. Please try connecting again.")
    body = resp.json()
    refresh = body.get("refresh_token")
    scopes = body.get("scope", "")
    if not refresh:
        raise SheetsError("Google did not return offline access. Please try again.")
    if DRIVE_SCOPE not in scopes.split():
        raise SheetsError("Google Drive access was not granted. Tick the Drive box and retry.")
    email = None
    if body.get("id_token"):
        # Straight from Google's token endpoint over TLS, so no signature check (OIDC 3.1.3.7).
        email = jwt.decode(body["id_token"], options={"verify_signature": False}).get("email")

    conn = await get_connection(db, org_id, user_id)
    if conn is None:
        conn = GoogleConnection(org_id=org_id, user_id=user_id)
        db.add(conn)
    conn.email = email
    conn.scopes = scopes
    conn.refresh_token_enc = encrypt_token(refresh)
    await db.flush()
    return conn


def _forget(conn: GoogleConnection) -> None:
    conn.refresh_token_enc = None
    conn.deleted_at = datetime.now(UTC)


async def disconnect(db: AsyncSession, org_id: str, user_id: str) -> None:
    """Revoke at Google (best effort) and drop the stored token."""
    conn = await get_connection(db, org_id, user_id)
    if conn is None:
        return
    try:
        token = decrypt_token(conn.refresh_token_enc)
        async with _client() as c:
            await c.post(REVOKE_URL, data={"token": token})
    except (NotConnected, httpx.HTTPError):
        pass  # the local token is gone either way; the user can also revoke in Google settings
    _forget(conn)
    await db.flush()


async def _access_token(db: AsyncSession, conn: GoogleConnection) -> str:
    refresh = decrypt_token(conn.refresh_token_enc)
    async with _client() as c:
        resp = await _call(
            c,
            "POST",
            TOKEN_URL,
            data={
                "refresh_token": refresh,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "grant_type": "refresh_token",
            },
        )
    if resp.status_code == 200:
        return resp.json()["access_token"]
    try:
        error = resp.json().get("error")
    except ValueError:
        error = None
    if error == "invalid_grant":
        # Revoked by the user, expired (Testing-mode apps: 7 days) or password reset.
        _forget(conn)
        await db.commit()  # persist before the caller's error path rolls back
        raise NotConnected
    raise SheetsError(f"Google token refresh failed ({resp.status_code}).")


# --- Sheets ------------------------------------------------------------------


def _ok(resp: httpx.Response) -> dict:
    if resp.is_success:
        return resp.json() if resp.content else {}
    if resp.status_code == 429:
        raise SheetsError("Google rate limit reached. Try again in a minute.")
    try:
        msg = resp.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        msg = resp.reason_phrase
    raise SheetsError(f"Google Sheets error {resp.status_code}: {msg}")


def _a1(tab: str) -> str:
    return "'" + tab.replace("'", "''") + "'"


def _cell(value):
    # RAW input stores strings literally (no formula evaluation), so no '-prefixing needed.
    return "" if value is None else value


async def get_export(
    db: AsyncSession, org_id: str, user_id: str, kind: str, target_id: uuid.UUID | None
) -> SheetExport | None:
    target = (
        SheetExport.target_id.is_(None) if target_id is None else SheetExport.target_id == target_id
    )
    return await db.scalar(
        select(SheetExport).where(
            SheetExport.org_id == org_id,
            SheetExport.user_id == user_id,
            SheetExport.kind == kind,
            target,
            SheetExport.deleted_at.is_(None),
        )
    )


async def push(
    db: AsyncSession,
    org_id: str,
    user_id: str,
    kind: str,
    target_id: uuid.UUID | None,
    table: Table,
) -> SheetExport:
    """Create the spreadsheet on first push, then overwrite ``table.tab`` only."""
    if len(table.rows) > MAX_ROWS:
        raise SheetsError(f"Too many rows for one sync ({len(table.rows)} > {MAX_ROWS}).")
    conn = await get_connection(db, org_id, user_id)
    if conn is None:
        raise NotConnected
    headers = {"Authorization": f"Bearer {await _access_token(db, conn)}"}
    export = await get_export(db, org_id, user_id, kind, target_id)
    values = [table.headers, *[[_cell(v) for v in row] for row in table.rows]]
    if table.ids is not None:  # pullable kind: leading id column so a pull can match rows
        values = [[ID_HEADER, *values[0]]] + [
            [i, *r] for i, r in zip(table.ids, values[1:], strict=True)
        ]

    async with _client() as c:
        sid = export.spreadsheet_id if export else None
        if sid:
            meta = await _call(
                c,
                "GET",
                f"{SHEETS_URL}/{sid}",
                params={"fields": "sheets.properties.title"},
                headers=headers,
            )
            if meta.status_code in (403, 404):
                sid = None  # deleted, or access lost after a reconnect: make a fresh one
            else:
                titles = {s["properties"]["title"] for s in _ok(meta).get("sheets", [])}
                if table.tab not in titles:  # user deleted/renamed our tab
                    _ok(
                        await _call(
                            c,
                            "POST",
                            f"{SHEETS_URL}/{sid}:batchUpdate",
                            json={"requests": [{"addSheet": {"properties": {"title": table.tab}}}]},
                            headers=headers,
                        )
                    )
        if not sid:
            created = _ok(
                await _call(
                    c,
                    "POST",
                    SHEETS_URL,
                    json={
                        "properties": {"title": f"CCOS - {table.name}"},
                        "sheets": [{"properties": {"title": table.tab}}],
                    },
                    headers=headers,
                )
            )
            sid, url = created["spreadsheetId"], created["spreadsheetUrl"]
            if export is None:
                export = SheetExport(org_id=org_id, user_id=user_id, kind=kind, target_id=target_id)
                db.add(export)
            export.spreadsheet_id, export.spreadsheet_url, export.tab = sid, url, table.tab
            # Remember the sheet now so a failure below can't orphan it into a duplicate.
            await db.commit()

        rng = _a1(table.tab)
        _ok(
            await _call(
                c, "POST", f"{SHEETS_URL}/{sid}/values/{quote(rng, safe='')}:clear", headers=headers
            )
        )
        _ok(
            await _call(
                c,
                "PUT",
                f"{SHEETS_URL}/{sid}/values/{quote(rng + '!A1', safe='')}",
                params={"valueInputOption": "RAW"},
                json={"values": values},
                headers=headers,
            )
        )

    export.tab = table.tab
    export.last_synced_at = datetime.now(UTC)
    export.row_count = len(table.rows)
    await db.flush()
    return export


async def read_tab(db: AsyncSession, org_id: str, user_id: str, export: SheetExport) -> list[list]:
    """Current cell values of the exported tab (numbers as numbers), header row first."""
    conn = await get_connection(db, org_id, user_id)
    if conn is None:
        raise NotConnected
    headers = {"Authorization": f"Bearer {await _access_token(db, conn)}"}
    async with _client() as c:
        resp = await _call(
            c,
            "GET",
            f"{SHEETS_URL}/{export.spreadsheet_id}/values/{quote(_a1(export.tab), safe='')}",
            params={"valueRenderOption": "UNFORMATTED_VALUE"},
            headers=headers,
        )
    if resp.status_code in (403, 404):
        raise SheetsError("The spreadsheet is gone or no longer accessible. Push again first.")
    return _ok(resp).get("values", [])
