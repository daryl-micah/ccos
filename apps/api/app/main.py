import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.api.routes import beta_applications, instagram_public, public_reports
from app.core.config import settings

PUBLIC_PREFIX = f"{settings.api_v1_prefix}/public/"
PUBLIC_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
}


class _DropShareTokens(logging.Filter):
    """Keep share-link tokens (they sit in the URL path) out of access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/public/reports/" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_DropShareTokens())
# httpx logs full request URLs at INFO; Graph calls carry access_token/client_secret there.
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(
    title="CCOS API",
    description="Creator Campaign Operating System — campaign-centric influencer CRM",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials="*" not in settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["meta"])
async def health() -> dict[str, str]:
    return {"status": "ok", "env": settings.env}


app.include_router(api_router, prefix=settings.api_v1_prefix)

# Outside api_router: an applicant has no org yet, so api_router's blanket
# get_tenant dependency would 403 every request before it reached here.
app.include_router(beta_applications.router, prefix=settings.api_v1_prefix, tags=["applications"])

# Outside api_router too: share-link viewers are anonymous. Org comes from the
# link row, never the request.
app.include_router(public_reports.router, prefix=settings.api_v1_prefix)

# Outside api_router: called by creators with no CCOS login, and by Meta.
app.include_router(instagram_public.router, prefix=settings.api_v1_prefix)


@app.middleware("http")
async def _public_headers(request: Request, call_next):
    # On every public response, errors included: no caching of a revocable
    # link, no indexing, and no token leak via Referer.
    response = await call_next(request)
    if request.url.path.startswith(PUBLIC_PREFIX):
        response.headers.update(PUBLIC_HEADERS)
    return response
