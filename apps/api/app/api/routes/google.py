"""Google account connection + "Export to Sheet" (one-way push, re-sync overwrites one tab).

The OAuth redirect URI points at the web BFF (``/api/v1/integrations/google/callback``),
so the callback arrives with the user's Clerk session like any other call; the signed
state must also match that same user/org, which blocks login-CSRF account swaps.
"""

import uuid
from datetime import datetime
from html import escape

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Tenant, get_tenant
from app.core.config import settings
from app.core.database import get_db
from app.services import google_sheets as gs
from app.services import sheet_pull
from app.services.reports import TABLES, rows_for

router = APIRouter(tags=["google"])


def _enabled() -> None:
    if not settings.google_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Google integration is not configured")


class GoogleStatus(BaseModel):
    enabled: bool
    connected: bool
    email: str | None = None


class GoogleConnectUrl(BaseModel):
    auth_url: str


class SheetExportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    target_id: uuid.UUID | None
    spreadsheet_id: str
    spreadsheet_url: str
    tab: str
    last_synced_at: datetime | None
    row_count: int


@router.get("/integrations/google/status", response_model=GoogleStatus)
async def google_status(db: AsyncSession = Depends(get_db), tenant: Tenant = Depends(get_tenant)):
    if not settings.google_enabled:
        return GoogleStatus(enabled=False, connected=False)
    conn = await gs.get_connection(db, tenant.org_id, tenant.user_id)
    return GoogleStatus(enabled=True, connected=conn is not None, email=conn and conn.email)


@router.get(
    "/integrations/google/connect",
    response_model=GoogleConnectUrl,
    dependencies=[Depends(_enabled)],
)
async def google_connect(tenant: Tenant = Depends(get_tenant)):
    """URL of Google's consent screen; the web app opens it in a popup."""
    return GoogleConnectUrl(auth_url=gs.auth_url(tenant.user_id, tenant.org_id))


def _page(message: str, code: int = 200, close: bool = False) -> HTMLResponse:
    script = "<script>window.close()</script>" if close else ""
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>Google</title>"
        f"<p style='font-family:sans-serif;padding:2rem'>{escape(message)}</p>{script}",
        status_code=code,
    )


@router.get("/integrations/google/callback", dependencies=[Depends(_enabled)])
async def google_callback(
    state: str = "",
    code: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    if not gs.check_state(state, tenant.user_id, tenant.org_id):
        return _page("This link expired or belongs to another account. Please try again.", 400)
    if error or not code:
        return _page("Google access was not granted. You can close this window.", 400)
    try:
        await gs.connect(db, tenant.org_id, tenant.user_id, code)
    except gs.SheetsError as exc:
        return _page(str(exc), 400)
    except httpx.HTTPError:
        return _page("Could not reach Google. Please try again.", 502)
    return _page("Google connected. You can close this window.", close=True)


@router.delete(
    "/integrations/google",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_enabled)],
)
async def google_disconnect(
    db: AsyncSession = Depends(get_db), tenant: Tenant = Depends(get_tenant)
):
    await gs.disconnect(db, tenant.org_id, tenant.user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _kind(kind: str) -> str:
    if kind not in TABLES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown export")
    return kind


@router.get(
    "/export/sheets/{kind}",
    response_model=SheetExportOut | None,
    dependencies=[Depends(_enabled)],
)
@router.get(
    "/export/sheets/{kind}/{target_id}",
    response_model=SheetExportOut | None,
    dependencies=[Depends(_enabled)],
)
async def get_sheet_export(
    kind: str,
    target_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """The caller's synced sheet for this export, or null if never pushed."""
    return await gs.get_export(db, tenant.org_id, tenant.user_id, _kind(kind), target_id)


@router.post(
    "/export/sheets/{kind}", response_model=SheetExportOut, dependencies=[Depends(_enabled)]
)
@router.post(
    "/export/sheets/{kind}/{target_id}",
    response_model=SheetExportOut,
    dependencies=[Depends(_enabled)],
)
async def push_sheet_export(
    kind: str,
    target_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Push the export to the caller's Google Sheet (created on first push).

    409 = no (or revoked) Google connection: the client should run the connect flow
    and retry.
    """
    table = await rows_for(db, _kind(kind), tenant.org_id, target_id)
    if table is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        return await gs.push(db, tenant.org_id, tenant.user_id, kind, target_id, table)
    except gs.NotConnected as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect your Google account") from exc
    except gs.SheetsError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach Google") from exc


class SheetPullOut(BaseModel):
    updated: int
    skipped_manual: int
    skipped_invalid: int
    unmatched: int


@router.post(
    "/export/sheets/poa/{target_id}/pull",
    response_model=SheetPullOut,
    dependencies=[Depends(_enabled)],
)
async def pull_sheet_export(
    target_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Read views/comments/likes/shares back from the caller's pushed POA tab.

    Manual (and verified) values are never overwritten. 409 = reconnect Google.
    """
    export = await gs.get_export(db, tenant.org_id, tenant.user_id, "poa", target_id)
    if export is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Push this export to a sheet first")
    try:
        values = await gs.read_tab(db, tenant.org_id, tenant.user_id, export)
        return await sheet_pull.pull(db, tenant.org_id, export, values)
    except gs.NotConnected as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect your Google account") from exc
    except gs.SheetsError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach Google") from exc
