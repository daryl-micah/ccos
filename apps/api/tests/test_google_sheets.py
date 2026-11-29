import json
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.core.auth import Tenant
from app.core.config import settings
from app.models import GoogleConnection, SheetExport
from app.services import google_sheets as gs
from tests.conftest import ORG_A, ORG_B
from tests.test_exports import API, seed

DRIVE = "https://www.googleapis.com/auth/drive.file"


class FakeGoogle:
    """In-memory stand-in for Google's token + Sheets REST endpoints."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.refresh = httpx.Response(200, json={"access_token": "at-1"})
        self.once: dict[tuple[str, str], httpx.Response] = {}  # (method, path suffix) -> reply
        self.values: dict[str, list] = {}
        self.created = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        self.calls.append((req.method, path))
        for (method, suffix), resp in list(self.once.items()):
            if req.method == method and path.endswith(suffix):
                del self.once[(method, suffix)]
                return resp
        if req.url.host == "oauth2.googleapis.com":
            if path == "/revoke":
                return httpx.Response(200)
            form = parse_qs(req.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                id_token = jwt.encode({"email": "a@example.com"}, "x" * 32, algorithm="HS256")
                return httpx.Response(
                    200,
                    json={
                        "access_token": "at-0",
                        "refresh_token": "rt-SECRET",
                        "scope": f"openid email {DRIVE}",
                        "id_token": id_token,
                    },
                )
            return self.refresh
        assert req.headers["authorization"].startswith("Bearer at-")
        if req.method == "POST" and path == "/v4/spreadsheets":
            self.created += 1
            sid = f"sheet{self.created}"
            return httpx.Response(
                200,
                json={"spreadsheetId": sid, "spreadsheetUrl": f"https://docs.google.com/{sid}"},
            )
        if req.method == "GET":
            return httpx.Response(200, json={"sheets": [{"properties": {"title": "Creators"}}]})
        if path.endswith(":clear"):
            return httpx.Response(200, json={})
        if req.method == "PUT":
            assert req.url.params["valueInputOption"] == "RAW"
            self.values[path] = json.loads(req.content)["values"]
            return httpx.Response(200, json={})
        return httpx.Response(200, json={})

    def count(self, method: str, suffix: str) -> int:
        return sum(1 for m, p in self.calls if m == method and p.endswith(suffix))


@pytest.fixture
def google(monkeypatch):
    for name, value in {
        "google_client_id": "cid",
        "google_client_secret": "csecret",
        "google_redirect_uri": "http://test/api/v1/integrations/google/callback",
        "google_token_key": Fernet.generate_key().decode(),
    }.items():
        monkeypatch.setattr(settings, name, value)
    fake = FakeGoogle()
    monkeypatch.setattr(gs, "transport", httpx.MockTransport(fake))
    slept: list[float] = []

    async def no_sleep(s):
        slept.append(s)

    monkeypatch.setattr(gs, "sleep", no_sleep)
    fake.slept = slept
    return fake


async def _connect(client) -> None:
    auth_url = (await client.get(f"{API}/integrations/google/connect")).json()["auth_url"]
    q = parse_qs(urlparse(auth_url).query)
    assert DRIVE in q["scope"][0].split()
    r = await client.get(
        f"{API}/integrations/google/callback", params={"state": q["state"][0], "code": "c"}
    )
    assert r.status_code == 200, r.text
    assert "window.close()" in r.text


async def test_connect_stores_only_encrypted_refresh_token(client, db, google):
    await _connect(client)
    conn = await db.scalar(select(GoogleConnection))
    assert "rt-SECRET" not in conn.refresh_token_enc
    assert conn.refresh_token_enc.startswith("v1:")
    assert gs.decrypt_token(conn.refresh_token_enc) == "rt-SECRET"
    status = (await client.get(f"{API}/integrations/google/status")).json()
    assert status == {"enabled": True, "connected": True, "email": "a@example.com"}


async def test_state_tamper_or_other_user_rejected(client, db, google, as_org):
    auth_url = (await client.get(f"{API}/integrations/google/connect")).json()["auth_url"]
    state = parse_qs(urlparse(auth_url).query)["state"][0]
    cb = f"{API}/integrations/google/callback"
    bad = state[:-4] + ("AAAA" if not state.endswith("AAAA") else "BBBB")
    assert (await client.get(cb, params={"state": bad, "code": "c"})).status_code == 400
    as_org(ORG_B)  # someone else completing A's consent link
    assert (await client.get(cb, params={"state": state, "code": "c"})).status_code == 400
    assert (await db.scalar(select(GoogleConnection))) is None
    assert google.count("POST", "/token") == 0


async def test_push_without_connection_409(client, db, google):
    camp = await seed(db)
    r = await client.post(f"{API}/export/sheets/creators/{camp.id}")
    assert r.status_code == 409


async def test_first_push_creates_then_resync_overwrites_same_tab(client, db, google):
    camp = await seed(db)
    await _connect(client)
    url = f"{API}/export/sheets/creators/{camp.id}"
    assert (await client.get(url)).json() is None

    first = await client.post(url)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["spreadsheet_id"] == "sheet1" and body["tab"] == "Creators"
    assert body["row_count"] == 2 and body["last_synced_at"]
    assert google.created == 1
    written = google.values["/v4/spreadsheets/sheet1/values/'Creators'!A1"]
    assert written[0][0] == "Creator"
    assert written[1][0] == "राज, Kumar"
    assert written[2][0].startswith("=HYPERLINK")  # RAW: stored as text, never evaluated

    second = await client.post(url)
    assert second.json()["spreadsheet_id"] == "sheet1"
    assert google.created == 1  # no duplicate spreadsheet
    assert google.count("POST", "'Creators':clear") == 2
    assert google.count("PUT", "'Creators'!A1") == 2
    assert google.count("POST", ":batchUpdate") == 0  # tab existed: no new tab
    assert (await client.get(url)).json()["spreadsheet_id"] == "sheet1"


async def test_deleted_spreadsheet_is_recreated(client, db, google):
    camp = await seed(db)
    await _connect(client)
    url = f"{API}/export/sheets/creators/{camp.id}"
    await client.post(url)
    google.once[("GET", "/sheet1")] = httpx.Response(404, json={})
    r = await client.post(url)
    assert r.json()["spreadsheet_id"] == "sheet2"
    assert len((await db.scalars(select(SheetExport))).all()) == 1


async def test_429_retries_honoring_retry_after(client, db, google):
    camp = await seed(db)
    await _connect(client)
    google.once[("PUT", "!A1")] = httpx.Response(429, headers={"Retry-After": "2"})
    r = await client.post(f"{API}/export/sheets/tracker")
    assert r.status_code == 200, r.text
    assert google.slept == [2.0]
    assert google.count("PUT", "'Tracker'!A1") == 2
    assert camp  # seeded data present


async def test_invalid_grant_drops_connection_and_409(client, db, google):
    camp = await seed(db)
    await _connect(client)
    google.refresh = httpx.Response(400, json={"error": "invalid_grant"})
    r = await client.post(f"{API}/export/sheets/creators/{camp.id}")
    assert r.status_code == 409
    rows = (await db.scalars(select(GoogleConnection))).all()
    assert len(rows) == 1 and rows[0].deleted_at is not None and rows[0].refresh_token_enc is None
    assert (await client.get(f"{API}/integrations/google/status")).json()["connected"] is False


async def test_other_user_cannot_see_or_sync_my_sheet(client, db, google, as_org):
    camp = await seed(db)
    await _connect(client)
    url = f"{API}/export/sheets/creators/{camp.id}"
    await client.post(url)
    as_org(Tenant(user_id="user_c", org_id=ORG_A.org_id, org_role="org:member"))
    assert (await client.get(url)).json() is None
    assert (await client.post(url)).status_code == 409
    as_org(ORG_B)
    assert (await client.post(url)).status_code == 404  # other org's campaign


async def test_disconnect_revokes_and_blanks_token(client, db, google):
    await _connect(client)
    r = await client.delete(f"{API}/integrations/google")
    assert r.status_code == 204
    assert google.count("POST", "/revoke") == 1
    conn = await db.scalar(select(GoogleConnection))
    assert conn.refresh_token_enc is None and conn.deleted_at is not None
    assert (await client.get(f"{API}/integrations/google/status")).json()["connected"] is False


async def test_disabled_when_unconfigured(client, monkeypatch):
    monkeypatch.setattr(settings, "google_token_key", "")
    assert (await client.get(f"{API}/integrations/google/status")).json()["enabled"] is False
    assert (await client.post(f"{API}/export/sheets/tracker")).status_code == 404
    assert (await client.get(f"{API}/integrations/google/connect")).status_code == 404


async def test_unknown_kind_404(client, google):
    assert (await client.post(f"{API}/export/sheets/nope")).status_code == 404
