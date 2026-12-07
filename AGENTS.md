# CCOS — Agent Instructions

## Structure

Monorepo (`pnpm@11.1.1` workspaces). Two apps, no shared packages yet:

- `apps/api/` — FastAPI · async SQLAlchemy 2.0 + asyncpg · Alembic · Python 3.12 (`uv`)
- `apps/web/` — Next.js 16 (App Router) · TypeScript (strict) · Tailwind v4 · TanStack Table · Recharts · Clerk

## Auth & tenancy

- Clerk session JWT, verified in `apps/api/app/core/auth.py`. `Depends(get_tenant)` yields `Tenant(user_id, org_id, org_role)`; users must have an active Clerk Organization.
- Every row carries `org_id` (`OrgScopedMixin`). Every route/query must filter by `tenant.org_id`; another org's row is a 404.
- Browser calls go through the Next BFF `apps/web/src/app/api/v1/[...path]/route.ts`, which attaches the Clerk token and proxies to the API.
- `core/clerk.py` is a small Clerk Backend API client (`set_public_metadata`, `is_org_member`).
- Public routers (no `get_tenant`) mount on `app` in `main.py`: `beta_applications`, and `instagram_public` (connect-link resolve, OAuth callback, Meta deauthorize/data-deletion with `signed_request`). The web page `/connect/instagram/[token]` is public in `proxy.ts` and calls the API server-side, not via the BFF.
- `Depends(require_admin)` (same file) allows only `org:admin` / `admin`. It guards payment writes and rows, TDS suggestions, the payments CSV, and `PATCH /influencers/{id}/tax`. Members read payment totals only.

## Quick start (local dev)

```bash
docker compose up -d postgres                  # Postgres :5433
cd apps/api && cp .env.example .env && uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload          # localhost:8000/docs
pnpm install && pnpm dev:web                   # localhost:3000
```

## Commands

| Action | Command |
|---|---|
| Frontend dev | `pnpm dev:web` |
| Frontend lint / typecheck | `pnpm --filter @ccos/web lint` / `pnpm --filter @ccos/web typecheck` |
| Frontend build | `pnpm build:web` |
| Backend lint / format | `cd apps/api && uv run ruff check .` / `uv run ruff format .` |
| Backend tests | `cd apps/api && uv run pytest` (needs `docker compose up -d postgres`) |
| Migration | `cd apps/api && uv run alembic upgrade head` |
| Docker full stack | `docker compose up -d` |

CLI jobs (`cd apps/api && uv run python -m app.cli <cmd>`), run daily by Heroku Scheduler:
`snapshot` (Instagram, all orgs), `youtube-snapshot`, `recompute-metrics`, `list-pending`, `approve <clerk_user_id>`.
Official Instagram API jobs (no-ops unless `INSTAGRAM_OFFICIAL_ENABLED`): `instagram-api-sync` (daily), `refresh-instagram-tokens` (daily), `capture-stories` (every 1-2h; stories vanish after 24h).

## Tests & CI

- `apps/api/tests/` run against real Postgres: DB `ccos_test` (override with `TEST_DATABASE_URL`), created and migrated with Alembic once per session, truncated between tests. `conftest.py` overrides `get_db`/`get_tenant` (`as_org(ORG_B)` switches tenant). Monkeypatch `clerk.is_org_member` and Instagram fetches; mock Graph by monkeypatching `instagram_api.http_client` with an `httpx.MockTransport` (`tests/test_instagram_api.py`); never hit the network.
- `.github/workflows/ci.yml` runs ruff check, ruff format --check, pytest, web lint and typecheck. `deploy.yml` (Heroku container push) runs via `workflow_run` only after CI succeeds on a push to main; manual `workflow_dispatch` skips that check.
- No frontend tests.

## Deploy

Heroku container registry via `.github/workflows/deploy.yml` (api + web). `Caddyfile` / `docker-compose.yml` describe a self-hosted droplet setup; unconfirmed whether still used.

## Quirks & gotchas

- **Postgres on host :5433** (container maps :5433→:5432). Use `POSTGRES_USER/PASSWORD/DB=ccos`.
- **`pnpm verifyDepsBeforeRun: false`** — set in `pnpm-workspace.yaml` and `.npmrc` because pnpm 11's pre-run install check aborts on the native-build approval gate.
- **Docker web build** sets `NEXT_ISOLATED_BUILD=1` — `next.config.ts` then skips looking for a monorepo root above `apps/web/`.
- **Settings cached at import time** via `@lru_cache` — reload the server to pick up `.env` changes.
- **`get_db`** guards `commit()`/`rollback()` with `session.is_active`, no `session.begin()`. Don't double-commit.
- **Jobs (`app/tasks.py`) own their engine** (`_engine_session()`), disposed in `finally`; they run outside request scope. Use one short session per influencer/CI so a failure can't poison the batch; never touch ORM objects after a rollback.
- **`collect-now` cooldown** is an in-process dict (5 min per org), per dyno.
- **Python 3.12 only** — `.python-version` and `pyproject.toml`.
- **`ruff` ignores B008** (FastAPI `Depends()`/`Query()` defaults).

## Design conventions

- **UUID PKs** on every entity.
- **Soft delete** everywhere (`deleted_at`; `crud.py` sets it instead of deleting). **Cascade soft delete exists**: `crud.remove()` recurses Campaign → CampaignInfluencer → Deliverable/Post/Metric/Insight; `crud.restore()` reverses it.
- **Generic metric table** — all measurements in `Metric` (name/value/source/scope). No per-entity metric columns.
- **Manual overrides always win.** Precedence is manual > `instagram_api` > scrape/other (incl. `sheet`) > `calculated`, via `metric_engine.pick()`; use it instead of ad-hoc "manual or newest".
- **`source`** tracks origin: `manual`, `instagram` (instagrapi scrape), `instagram_api` (creator-authorized Graph API, shown as "Verified"; users cannot create it via `/metrics`), `youtube`, `sheet` (pulled from the user's pushed POA Google Sheet tab via `services/sheet_pull.py`, `POST /export/sheets/poa/{campaign}/pull`; views/comments/likes/shares only, never over manual/`instagram_api`; the POA push carries a leading `CCOS ID` column), `calculated`, etc.
- **Instagram tokens** live Fernet-encrypted in `instagram_connections.access_token_enc` (`INSTAGRAM_TOKEN_KEY`, comma-separated for rotation). Never log or return them.
- **Two engagement rates** — `engagement_rate` (÷ followers) and `engagement_rate_reach` (÷ views); both include shares in the numerator.
- **Derived metrics** (ER, CPV, CPM, CPA, ROAS) stored as `source=calculated`, upserted in place.
- **Payments are a ledger, not Metric.** The rule: "what happened" (views, ER) goes in `Metric`; "who owes or paid whom, and when" goes in `payments` (one row per instalment). `CampaignInfluencer.cost` stays the agreed fee. Payment status and FY totals are derived at query time and never stored. The FY runs Apr-Mar and uses `paid_on`. A `paid` row can't be deleted: set it to `cancelled`. Money is `Decimal` end to end, and JSON carries it as strings.
- **PAN: only the last 4 chars are stored** (`pan_last4`, `pan_status`). The full PAN is checked in the route and then thrown away. Never log it or echo it. TDS (`services/tds.py`) is only a suggestion: its rates and thresholds come from `Settings` (`TDS_*` env vars), they need a CA's sign-off, and a manual `tds_amount` always wins.

## Known bugs

None currently known.

Fixed since the last audit: delete-handler rejections (all have try/catch), stale job sessions (per-row sessions), swallowed Instagram sessionid login error, `undefined as T` on 204 (now `requestVoid`). `qs` dropping "" is intentional ("" = no filter).

## Other instruction files

- `apps/web/AGENTS.md` — Next.js version note.
- `apps/web/CLAUDE.md` — generic behavioral guidelines.
- `PRODUCT.md` — product spec, roadmap, decisions log.
