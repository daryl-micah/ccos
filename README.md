# CCOS — Creator Campaign Operating System

A campaign-centric influencer CRM that replaces the tangle of Google Sheets,
scattered notes, and manual reports that marketing teams use to run creator
campaigns. CCOS keeps campaigns, creators, deliverables, and performance data
in one place — and turns the history into cross-campaign intelligence.

> **Manual-first by design.** Every field can be typed in by hand; the
> Instagram, metric-engine, and AI modules only *enhance* the workflow. The
> product never depends on a third-party API being reachable.

For the full product spec, roadmap, and the running decisions log, see
[PRODUCT.md](PRODUCT.md).

---

## What it does

CCOS is built around three jobs: **Campaign Operations**, an **Influencer CRM**,
and **Performance Intelligence** — with automation layered on top.

### Campaign operations

- **Campaigns** — create and edit marketing initiatives with brand, objective,
  budget, status (Draft / Active / Completed), dates, and notes.
- **Per-campaign roster** — add creators to a campaign with cost, deliverables,
  status (Planned → Negotiating → Confirmed → Posted → Completed), and remarks.
- **"Closed by" attribution** — each creator on a campaign is tagged with the
  **agency** that sourced them (or in-house). Attribution is recorded *per
  campaign*, because an agency's roster changes from one campaign to the next.
- **Agency roster import** — drop in the Excel a talent agency sends for a
  campaign (name / contact / handle). CCOS matches each row to a master creator
  by handle then name, auto-creates anyone new, and links them to the campaign
  under that agency. Idempotent — re-importing skips creators already on the
  campaign.
- **Deliverables** — track content commitments (Reel, Story, Carousel, YouTube
  Short / Video) with quantity, due/posted dates, status, and link. A
  deliverable auto-completes when its live post goes live.

### Influencer CRM

- **Master creator records** — one record per creator (handles, city, country,
  category, language, manager, contact), reused across every campaign.
- **Cross-campaign history** — see every campaign a creator has been part of and
  how they performed, so institutional knowledge accumulates over time.
- **Live post insights** — paste the link to a published post and track its
  real-world numbers (likes, comments, views, engagement rate). Manual entry is
  the baseline; the Instagram collector enriches the same post automatically.
- **Human insights & notes** — record qualitative observations ("strong
  Bangalore audience", "fast approvals") against a creator-in-campaign.

### Performance intelligence

- **Generic, source-attributed metrics** — every number is stored in one
  flexible metric table tagged with its origin (`manual`, `instagram`,
  `youtube`, `calculated`, …). No schema explosion, full transparency, and
  **manual overrides always win**.
- **Derived-metric engine** — auto-computes the KPIs teams care about from the
  entered numbers: **engagement rate**, **CPV**, **CPM**, **CPA**, and **ROAS**,
  stored as `source=calculated` and recomputed in place.
- **Two engagement rates** — `ER (followers)` = engagement ÷ followers (the
  industry standard, always low for mega accounts) and `ER (reach)` =
  engagement ÷ views (for video/reels, comparable to HypeAuditor-style numbers).
  Both fold in manually-entered shares, which Instagram's API omits.
- **Dashboard** — KPI cards (total creators, spend, revenue) and a spend chart
  at a glance.
- **Cross-campaign analytics** — which creators, cities, and categories perform
  best; lowest CPV; highest ROAS; best campaign; and repeat-collaboration
  candidates — surfaced as highlight cards and ranking tables.

### Automation & collectors

- **Instagram module** — connect a session (browser `sessionid` cookie or
  username/password; only the session is persisted, never the password) and
  sync profile stats. Adding an Instagram post link auto-fetches its likes,
  comments, and views.
- **Historical tracking** — a Heroku Scheduler job (`python -m app.cli snapshot`) snapshots Instagram profiles
  daily; an influencer's growth-over-time chart is driven by a trends endpoint.
- **AI layer (Groq)** — natural-language insights and budget recommendations
  ("ROAS consistently above campaign average", "shift budget toward Bangalore").
  Powered by Groq; disabled with a clear message when no API key is set.

### Spreadsheet bridge (import / export)

Teams keep their existing sheets and adopt CCOS in parallel — no migration cliff.

- **Import** — bulk-create influencers from CSV/Excel with header aliasing, plus
  the agency roster import described above.
- **Export** — readable `.xlsx` workbooks that mirror the columns teams already
  use:
  - **POA – Supply** (primary) — one row per live post, matching the marketing
    team's master tracker layout.
  - **Full campaign workbook** — Summary, Deliverables, Posts, and Metrics
    sheets.
  - **Per-campaign creators** and **per-campaign posts** extracts.
  - **Campaigns tracker** — one row per campaign with the aggregated funnel.

---

## Screens

| Route | What's there |
| --- | --- |
| `/` | Dashboard — KPI cards + spend chart |
| `/campaigns` | Campaign list + create; Tracker export |
| `/campaigns/[id]` | Campaign detail — creator roster, "closed by", exports |
| `/campaigns/[id]/creators/[ciId]` | Creator-in-campaign — deliverables, live posts, per-post metrics, derived KPIs |
| `/influencers` | Creator list + create + CSV/Excel import |
| `/influencers/[id]` | Creator detail — cross-campaign history, Instagram, growth chart |
| `/analytics` | Cross-campaign analytics + AI insights |

---

## Tech stack

- **Frontend** — Next.js (App Router) · TypeScript · Tailwind v4 · TanStack
  Table · Recharts
- **Backend** — FastAPI · async SQLAlchemy 2.0 + asyncpg · Pydantic · Alembic
- **Data** — PostgreSQL (UUID PKs, soft delete)
- **Background jobs** — in-process (FastAPI `BackgroundTasks` for on-demand
  sync; a scheduled `app.cli` run for the daily snapshot)
- **Collectors** — Instagram via `instagrapi`
- **AI** — Groq (`llama-3.3-70b-versatile` by default)

---

## Monorepo layout

```
apps/
  web/   Next.js frontend (TypeScript, Tailwind, TanStack Table, Recharts)
  api/   FastAPI backend — models, CRUD, services, background jobs
docker-compose.yml   Postgres + api + web + caddy
PRODUCT.md           Product spec, roadmap, and decisions log
```

---

## Prerequisites

- Node 20+ and pnpm 11+
- Python 3.12 (managed via [`uv`](https://docs.astral.sh/uv/))
- Docker (for local Postgres)

## Quick start (local dev)

```bash
# 1. Start infra (Postgres on host :5433)
docker compose up -d postgres

# 2. Backend
cd apps/api
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
# API + interactive docs at http://localhost:8000/docs

# 3. Frontend (from the repo root, in another terminal)
pnpm install
pnpm dev:web
# App at http://localhost:3000
```

Background jobs (Instagram snapshots, recompute) run in-process — no
separate worker to start. The "Sync Now" button fires one via FastAPI
`BackgroundTasks`; in dev you can also trigger them directly:

```bash
cd apps/api
uv run python -m app.cli snapshot            # Instagram snapshot
uv run python -m app.cli recompute-metrics   # recompute derived KPIs
```

### Configuration

- **Backend** — copy `apps/api/.env.example` to `.env`. Set `GROQ_API_KEY` to
  enable the AI layer (it degrades gracefully without one). Instagram is
  connected at runtime via the Connect flow.
- **Google Sheets push** (optional) — set `GOOGLE_CLIENT_ID`,
  `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` and `GOOGLE_TOKEN_KEY`
  (see `.env.example`). In Google Cloud: enable the Sheets API, create an
  OAuth client (Web application) whose redirect URI is
  `https://<web-host>/api/v1/integrations/google/callback` per environment,
  and a consent screen with only the `drive.file` scope (plus `openid email`),
  published to Production (Testing-mode refresh tokens expire in 7 days).
  Without these, "Export to Sheet" is hidden and CSV/Excel downloads remain.
- **Frontend** — `NEXT_PUBLIC_API_URL` points the web app at the API
  (defaults to the local backend).

## Run everything with Docker

```bash
docker compose up -d   # postgres + api + web + caddy
# Web → http://localhost:3000   API → http://localhost:8000/docs
```

---

## Project status

Phases 1–6 and 8 of the roadmap are built: spreadsheet replacement, the metric
engine, the Instagram and YouTube collectors, historical tracking, analytics,
Excel reports, and the Groq-powered AI layer. Also shipped: client report
links, a creator payments ledger, CSV export and one-way Google Sheets push.
Not built yet: monthly reports (Phase 7) and Sheets → CCOS / two-way sync.
See [PRODUCT.md](PRODUCT.md) for the full phased
plan and the dated decisions log.
