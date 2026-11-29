import time

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from app.core.auth import Tenant, get_tenant
from app.schemas.instagram import InstagramStatus
from app.services import instagram
from app.tasks import collect_all_instagram

router = APIRouter(prefix="/instagram", tags=["instagram"])

COOLDOWN_SECONDS = 300
# shortcut: in-process dict, per dyno; move to DB if >1 dyno.
_last_run: dict[str, float] = {}


@router.get("/status", response_model=InstagramStatus)
async def instagram_status():
    return instagram.get_status()


@router.post("/collect-now")
async def collect_now(background_tasks: BackgroundTasks, tenant: Tenant = Depends(get_tenant)):
    """Snapshot the caller's org's Instagram stats in the background."""
    now = time.monotonic()
    wait = COOLDOWN_SECONDS - (now - _last_run.get(tenant.org_id, -COOLDOWN_SECONDS))
    if wait > 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Sync ran recently; try again later",
            headers={"Retry-After": str(int(wait) + 1)},
        )
    _last_run[tenant.org_id] = now
    background_tasks.add_task(collect_all_instagram, org_id=tenant.org_id)
    return {"status": "started"}
