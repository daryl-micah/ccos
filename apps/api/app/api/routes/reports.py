import uuid
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Tenant, get_tenant, require_admin
from app.core.database import get_db
from app.crud import CRUD
from app.models import Influencer
from app.schemas.influencer import InfluencerCreate, InfluencerOut
from app.services.imports import parse_influencer_links, parse_influencer_rows
from app.services.payments import build_payments_csv
from app.services.reports import (
    build_campaign_creators_report,
    build_campaign_poa_report,
    build_campaign_posts_report,
    build_campaign_report,
    build_tracker_report,
)
from app.services.tds import fy_of

router = APIRouter(tags=["reports"])

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

influencer_crud = CRUD(Influencer)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _validate_rows(rows: list[dict]) -> list[InfluencerCreate]:
    """Validate every row up front so a bad one fails the import before any create."""
    out = []
    for n, row in enumerate(rows, start=1):
        try:
            out.append(InfluencerCreate(**row))
        except ValidationError as exc:
            detail = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Row {n}: {detail}") from exc
    return out


def _xlsx_response(buf, filename: str) -> StreamingResponse:
    return StreamingResponse(
        buf,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


def _csv_response(data: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get("/export/campaigns/{campaign_id}")
async def export_campaign(
    campaign_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Download a full Excel workbook (creators, deliverables, posts, metrics)."""
    result = await build_campaign_report(db, campaign_id, tenant.org_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")
    return _xlsx_response(*result)


@router.get("/export/campaigns/{campaign_id}/poa")
async def export_campaign_poa(
    campaign_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Single 'POA - Supply' sheet (one row per live post, master-tracker layout)."""
    result = await build_campaign_poa_report(db, campaign_id, tenant.org_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")
    return _xlsx_response(*result)


@router.get("/export/campaigns/{campaign_id}/creators")
async def export_campaign_creators(
    campaign_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Campaign-wise creators Excel (one row per creator + metrics)."""
    result = await build_campaign_creators_report(db, campaign_id, tenant.org_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")
    return _xlsx_response(*result)


@router.get("/export/campaigns/{campaign_id}/posts")
async def export_campaign_posts(
    campaign_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Campaign-wise posts Excel (one row per live post + metrics)."""
    result = await build_campaign_posts_report(db, campaign_id, tenant.org_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found")
    return _xlsx_response(*result)


@router.get("/export/payments.csv")
async def export_payments_csv(
    fy: str | None = Query(None, description="e.g. 2025-26; default current FY"),
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(require_admin),
):
    """Accountant CSV: one row per paid payment in the FY (admin only: PAN/GSTIN)."""
    try:
        data, filename = await build_payments_csv(db, tenant.org_id, fy or fy_of(date.today()))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return _csv_response(data, filename)


@router.get("/export/tracker")
async def export_tracker(db: AsyncSession = Depends(get_db), tenant: Tenant = Depends(get_tenant)):
    """Overall campaigns tracker Excel (all campaigns, aggregated)."""
    buf, filename = await build_tracker_report(db, tenant.org_id)
    return _xlsx_response(buf, filename)


class ImportResult(BaseModel):
    created: int
    created_influencers: list[InfluencerOut]


@router.post("/import/influencers", response_model=ImportResult)
async def import_influencers(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Bulk-create influencers from a CSV or Excel upload."""
    too_big = HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File exceeds 5 MB")
    if file.size is not None and file.size > MAX_UPLOAD_BYTES:
        raise too_big
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise too_big
    try:
        rows = parse_influencer_rows(file.filename or "upload", content)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - surface parse failures to the client
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Could not read file: {exc}") from exc

    if not rows:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No rows with a name column were found.",
        )

    created = [
        await influencer_crud.create(db, data, org_id=tenant.org_id)
        for data in _validate_rows(rows)
    ]
    return ImportResult(created=len(created), created_influencers=created)


class LinksImportRequest(BaseModel):
    links: str


class LinksImportResult(BaseModel):
    created: int
    created_influencers: list[InfluencerOut]
    skipped: list[str]


@router.post("/import/influencers/links", response_model=LinksImportResult)
async def import_influencer_links(
    payload: LinksImportRequest,
    db: AsyncSession = Depends(get_db),
    tenant: Tenant = Depends(get_tenant),
):
    """Bulk-create influencers from a pasted list of Instagram/YouTube profile links."""
    rows, skipped = parse_influencer_links(payload.links)
    if not rows:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No valid Instagram or YouTube profile links were found.",
        )
    created = [
        await influencer_crud.create(db, data, org_id=tenant.org_id)
        for data in _validate_rows(rows)
    ]
    return LinksImportResult(created=len(created), created_influencers=created, skipped=skipped)
