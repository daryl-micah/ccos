# Creator Campaign Operating System (CCOS)

> **The living product document for CCOS.** It captures both *what we're
> building* — vision, scope, entity model, and the phased roadmap — and
> *what we've decided* along the way, recorded in the [Decisions Log](#decisions-log)
> near the bottom. Keep both halves current as scope and design choices are made.

## Project Vision

Build a campaign-centric creator management platform that replaces spreadsheets used by marketing teams.

The platform enables companies to:

* Organize influencer campaigns.
* Track creator relationships.
* Store campaign metrics.
* Combine automatic social insights with manual data entry.
* Generate reports and historical intelligence.
* Build institutional knowledge around creators.

---

# Problem Statement

Current workflow:

```text
Google Sheets
↓
Manual metrics
↓
Scattered notes
↓
No history
↓
Difficult reporting
```

Problems:

* Campaign data scattered across sheets.
* Duplicate work.
* No creator history.
* No metric standardization.
* No derived KPI calculations.
* No cross-campaign insights.
* Difficult collaboration.

---

# Product Scope

This is NOT an influencer discovery platform.

This is NOT a HypeAuditor alternative.

Automatic social insights are only one module.

Primary focus:

> Campaign Operations + Influencer CRM + Performance Intelligence.

---

# Target Users

## Marketing Manager

Responsible for:

* Campaign execution
* Budget tracking
* Reporting

---

## Influencer Marketing Team

Responsible for:

* Managing creators
* Recording insights
* Deliverable tracking

---

## Product Companies

Examples:

* Pronto
* Consumer brands
* D2C startups
* Hyperlocal service businesses

---

# High-Level Architecture

```text
Frontend (Next.js)
        ↓
FastAPI Backend
        ↓
PostgreSQL
        ↓
In-process jobs (Heroku Scheduler via app.cli)
        ↓
Instagram + YouTube collectors
```

---

# Tech Stack

## Frontend

### Next.js

Reason:

* Excellent Codex support.
* Server actions.
* Easy deployment.

---

### TypeScript

Reason:

Strong typing and maintainability.

---

### TailwindCSS

Reason:

Fast UI development.

---

### Shadcn UI

Reason:

Composable components.

---

### TanStack Table

Reason:

Spreadsheet-like tables.

---

### Recharts

Reason:

Analytics and charts.

---

## Backend

### FastAPI

Reason:

* Excellent with Codex.
* Typed APIs.
* Async support.
* Pydantic models.

---

### SQLAlchemy

ORM layer.

---

### Alembic

Database migrations.

---

## Database

### PostgreSQL

Reason:

Relational structure fits campaigns and metrics.

---

## Background Processing

In-process async jobs (`apps/api/app/tasks.py`), run from the CLI
(`python -m app.cli ...`) by Heroku Scheduler, or via FastAPI
`BackgroundTasks` for "Sync Now". No Redis, no Celery, no queue. (Supersedes
the original Redis/Celery plan.)

---

## Authentication

### Clerk

Clerk session JWTs verified in FastAPI (`core/auth.py`); Clerk Organizations
are the tenant (`org_id` on every row). (Supersedes the original Better Auth
plan.)

---

## Deployment

Frontend and backend: Heroku, container images pushed by
`.github/workflows/deploy.yml`. Database: Heroku Postgres. A Docker Compose +
Caddy setup for a self-hosted droplet is still in the repo (`Caddyfile`,
`docker-compose.yml`); not confirmed as in use. (Supersedes Vercel / Railway /
Neon / Upstash.)

---

# Core Design Principles

## Campaign-Centric

Campaigns are first-class entities.

Everything belongs to campaigns.

---

## Manual First

The platform should never depend on APIs.

Users can enter everything manually.

Automation only enhances workflows.

---

## Flexible Metrics

Avoid adding hundreds of columns.

Metrics should be extensible.

---

## Historical Intelligence

Data should accumulate over time.

History becomes the moat.

---

# Entity Model

---

# Campaign

Represents a marketing initiative.

Examples:

* Bangalore Launch
* Summer Campaign
* House Help Expansion

Fields:

```yaml
id
name
brand
objective
budget
status
start_date
end_date
notes
```

Status:

* Draft
* Active
* Completed

---

# Influencer

Master creator record.

Fields:

```yaml
id
name
instagram_username
youtube_channel
city
country
category
language
manager_name
email
phone
notes
```

Examples:

Categories:

* Tech
* Lifestyle
* Fitness
* Parenting

---

# CampaignInfluencer

Joins campaigns and influencers.

Fields:

```yaml
campaign_id
influencer_id
agency_id        # who sourced this creator for this campaign; null = in-house
cost
deliverables
status
remarks
```

The agency is recorded **per campaign** (not on the master influencer),
because an agency's roster changes campaign to campaign — the same creator
may be agency-sourced in one campaign and in-house in another. This field
drives the "closed by" column. See the Agency entity below.

Status:

* Planned
* Negotiating
* Confirmed
* Posted
* Completed

---

# Agency

A talent agency that supplies creators for campaigns (e.g. Barcode, Flynt).
"In-house" = no agency (the brand team sourced the creator directly).

Fields:

```yaml
id
name
notes
```

Agencies send a **different Excel of creators per campaign** (name,
contact, handle). The roster import (`POST /campaigns/{id}/import-roster`)
ingests that file: matches each row to a master influencer by handle then
name, creates the influencer if new, and links them to the campaign tagged
with the agency. Idempotent — creators already on the campaign are skipped.

---

# Deliverable

Represents content commitments.

Fields:

```yaml
campaign_influencer_id
type
quantity
due_date
posted_date
status
link
```

Types:

* Reel
* Story
* Carousel
* YouTube Short
* YouTube Video

---

# Post (Live Post Insights)

Once a campaign goes live, users paste the link to the actual published
post and record its real-world performance.

A Post represents one published piece of content tied to a deliverable.
Users enter the live link and then see/track per-post insight metrics
(likes, comments, engagement rate, etc.).

Fields:

```yaml
id
deliverable_id        # optional — links the live post to its commitment
campaign_influencer_id
url                   # the live post link
platform              # instagram | youtube | other
posted_at
notes
```

Per-post metrics are stored in the generic Metric table, scoped to the
post (see Metric System below). This lets a single deliverable's live
post carry its own likes / comments / views / engagement_rate without
schema changes.

Manual entry is the baseline: a user can paste a link and type in the
numbers. Automated collectors (Phases 3–4) can later enrich the same
post, but manual overrides always win.

---

# Insight

Human observations.

Examples:

```text
Strong Bangalore audience.

Good conversion quality.

Fast approvals.

Should collaborate again.
```

Fields:

```yaml
campaign_influencer_id
note
created_by
created_at
```

---

# Metric System

Use a generic metric table.

Fields:

```yaml
id
campaign_influencer_id
post_id               # optional — set when the metric belongs to a live post
metric_name
metric_value
source
captured_at
```

A metric is scoped to a campaign-influencer by default, or to a specific
live Post when `post_id` is set. This keeps per-post insights (likes,
comments, engagement_rate on an individual published link) in the same
generic table without new columns or tables.

Source:

* manual
* instagram
* youtube
* firebase
* appsflyer
* branch
* calculated

---

# Supported Metrics

## Awareness Metrics

* followers
* views
* reach
* impressions

---

## Engagement Metrics

* likes
* comments
* saves
* shares

---

## Conversion Metrics

* installs
* leads
* bookings
* purchases

---

## Commercial Metrics

* spend
* revenue

---

## Derived Metrics

* engagement_rate
* cpv
* cpm
* cpa
* roas

---

# Phase 1

## Spreadsheet Replacement

Goal:

Replace Google Sheets.

Features:

### Campaigns

CRUD operations.

---

### Influencers

Master creator database.

---

### Deliverables

Track content commitments.

---

### Manual Metric Entry

Users can add:

* views
* reach
* installs
* bookings
* revenue

---

### Notes

Campaign learnings.

---

### Live Post Insights

Users paste the link of a live post (the result of a campaign) and
record its insight metrics manually:

* likes
* comments
* views
* engagement_rate

Metrics are tied to the specific post so a campaign's actual published
content can be tracked, not just the deliverable commitment.

---

### CSV / Excel Import + Export

* Import existing campaign / influencer / metric data from CSV or Excel.
* Export reports back out to Excel.

Removes the migration barrier — teams keep their sheets and adopt CCOS
in parallel.

---

### Dashboard

Show:

* total influencers
* spend
* revenue
* campaign KPIs

---

# Phase 2

## Metric Engine

Goal:

Automatic KPI calculations.

Derived metrics:

### Engagement Rate

Instagram:

```text
(avg likes + avg comments)
÷ followers × 100
```

---

### CPV

```text
cost ÷ views
```

---

### CPM

```text
(cost × 1000)
÷ impressions
```

---

### CPA

```text
cost ÷ acquisitions
```

---

### ROAS

```text
revenue ÷ cost
```

---

# Phase 3

## Instagram Module

Purpose:

Reduce manual effort.

Technology:

instagrapi (replaced the original Instaloader plan)

Collected:

### Profile

* followers
* following
* post count

---

### Posts

Latest 12–50 posts.

Store:

* likes
* comments
* timestamps
* captions

---

Calculate:

* average likes
* average comments
* posting frequency
* top posts
* engagement rate

Source:

instagram

Manual override should always be allowed.

---

# Phase 4

## YouTube Module

Technology:

YouTube Data API

Collect:

### Channel

* subscribers
* total videos

### Videos

Latest 20–50 videos.

Metrics:

* views
* likes
* comments

Calculate:

* average views
* average likes
* upload frequency
* engagement rate

Source:

youtube

---

# Phase 5

## Historical Tracking

Daily jobs.

Store snapshots.

Example:

```yaml
date
followers
engagement_rate
avg_views
```

Enables:

* trend analysis
* growth charts
* campaign comparisons

---

# Phase 6

## Analytics

Questions answered:

### Which creators perform best?

---

### Which cities perform best?

---

### Which categories perform best?

---

### Lowest CPV?

---

### Highest ROAS?

---

### Best campaign?

---

### Repeat collaboration candidates?

---

# Phase 7

## Reports

Export:

* CSV
* Excel

Generate:

* Campaign summaries
* Creator scorecards
* Monthly reports

Goal:

Keep exported data mapped to a clean, **readable Excel format** that
mirrors the columns teams already use. The point is that adopting CCOS
does not force teams to abandon their existing spreadsheet workflow —
they can always pull a familiar sheet back out.

Suggested workbook layout:

* Campaign summary sheet — one row per influencer, key metrics
* Deliverables sheet
* Posts sheet — live links + per-post insights
* Metrics sheet — raw + derived KPIs

Full migration off spreadsheets is a long-term product vision, not a
near-term requirement.

---

# Phase 8

## AI Layer

Natural language insights.

Examples:

```text
Creator performs well in Bangalore.

Reels outperform stories.

ROAS consistently above campaign average.

Audience quality appears strong.
```

Questions:

* Which creators should we retain?
* Which creators underperformed?
* Which campaign delivered best ROI?
* Which city should receive more budget?

---

# System Decisions

## Use UUIDs Everywhere

Avoid integer IDs.

---

## Soft Delete Records

Never lose campaign history.

---

## Generic Metric Table

Prevents schema explosions.

Allows future integrations.

---

## Background Jobs

All collectors run asynchronously.

Never block user requests.

---

## Source Attribution

Every metric records origin.

Examples:

* manual
* instagram
* youtube
* calculated

This provides transparency.

---

## Manual Overrides Always Win

Human-entered data takes precedence.

---

## API-First Backend

FastAPI should expose REST endpoints.

Allows future:

* mobile app
* integrations
* AI agents

---

# Google Sheets & Excel Integration

Phased rollout so teams never have to abandon their current workflow.

## Integration Phase 1 — CSV / Excel Import + Export

* Import campaign / influencer / metric data from CSV or Excel.
* Export readable Excel reports.
* No live connection — deliberate import/export actions.

(Delivered as part of product Phase 1 + Phase 7.)

## Integration Phase 2 — One-Way Sheet Sync

* Direction: Google Sheet → CCOS dashboard.
* CCOS reads from a linked sheet and populates data.
* Reduces manual data entry.
* Status (2026-12-07): built as a narrow on-demand pull of the POA tab's
  Views / Comments / Likes / Shares ("Pull from Sheet"). Linking arbitrary
  existing sheets is not built.

## Integration Phase 3 — Full Two-Way Sync

* CCOS becomes the source of truth.
* Changes reflect back to Google Sheets.
* Highest complexity — only after the platform is trusted.

---

# Decisions Log

Running log of scope decisions made during development.

## 2026-12-07

* **Sheets phase 2: one-way Sheet to CCOS pull** — Owner decisions: (1) the
  source is the tab CCOS already pushed (via `SheetExport`), so no new Google
  scope; (2) on demand only, a "Pull from Sheet" button beside the push
  button, with no CLI or scheduled job; (3) manual CCOS entries always win.
  Only the POA tab is pullable (the Tracker is campaign-level aggregates with
  no per-record rows), and only Views, Comments, Likes and Shares; money,
  payments and PAN never come in via the sheet. The POA push gains a leading
  `CCOS ID` (post id) column so rows match reliably; xlsx/CSV are unchanged,
  but the POA Shares column now shows the stored value instead of blank.
  Pulled values are `source=sheet` Metric rows, upserted per post+metric.
  **`sheet` ranks in the scrape/other tier in `pick()`** (below manual and
  `instagram_api`, above `calculated`); confirmed by the owner. Manual or
  verified values are counted as `skipped_manual`; negative and non-numeric
  cells as `skipped_invalid`; blank cells are ignored (no opinion); ids not in the caller's org and campaign as
  `unmatched`. Derived metrics are recomputed after a pull.

## 2026-12-03

* **Deploy is gated on CI** — `deploy.yml` now triggers on `workflow_run` of
  the CI workflow instead of every push to main, and deploys only when CI
  concluded `success` for a push. Manual `workflow_dispatch` still deploys
  without that check.

## 2026-11-29

* **Official Instagram API; instagrapi becomes the fallback** — Creators
  connect their own Business/Creator account through Instagram API with
  Instagram Login (scopes `instagram_business_basic`,
  `instagram_business_manage_insights`) via a single-use, 7-day connect link
  that needs no CCOS login. Insights land as `source=instagram_api` and show
  a "Verified" badge. Precedence is now **manual > instagram_api > scrape >
  calculated** (`metric_engine.pick`), and a post synced by both sources
  counts once in CI KPIs. Tokens are Fernet-encrypted (`INSTAGRAM_TOKEN_KEY`,
  MultiFernet for rotation; losing every key loses every connection). Ships
  dark behind `INSTAGRAM_OFFICIAL_ENABLED`; `INSTAGRAM_SCRAPE_FALLBACK_ENABLED`
  keeps scraping unconnected creators until coverage is good enough to drop
  it. Business Discovery, audience demographics, webhooks and paging past the
  latest 50 media are out for now. Stories are stored only when they match a
  pending STORY deliverable.

* **Client report link** — A campaign owner can create, list and revoke share
  links that serve a live, read-only report at `/r/<token>` with no CCOS
  login. The public API returns an allowlisted report by token, with an
  optional PIN, per-link lockout, a per-IP rate limit and
  no-store/noindex/no-referrer headers. Tokens and PINs are stored hashed.
  Only `/api/v1/public/reports/<token>` skips the Clerk token in the BFF. The
  org name and logo come from Clerk with a 10 min cache.

* **Creator payments ledger** — Payments are ledger rows, not `Metric`: one
  row per instalment with amount, TDS, status, dates, mode and references.
  `CampaignInfluencer.cost` stays the agreed fee; status and FY totals
  (Apr-Mar, by `paid_on`) are derived at query time. Writes, rows, TDS
  suggestions and the payments CSV are admin-only (`require_admin`); members
  see totals. A `paid` row can't be deleted, only set to `cancelled`. Only
  PAN last 4 plus a status are stored. TDS is a config-driven suggestion
  (`TDS_*` env vars) labelled "verify with your CA", and a manual
  `tds_amount` wins. Soft delete and restore of a campaign creator cascade to
  its payments.

* **CSV export and Google Sheets push (plan 06.A)** — Creators, posts, POA
  and tracker exports now share one row layer, so Excel, CSV
  (`?format=csv`, UTF-8 BOM, formula-escaped cells) and Sheets render the
  same table; xlsx output is unchanged. "Export to Sheet" pushes via per-user
  Google OAuth with only the `drive.file` scope; the refresh token is
  Fernet-encrypted (`GOOGLE_TOKEN_KEY`). The first push creates the
  spreadsheet and a re-sync clears and rewrites one tab only. The feature is
  hidden while any `GOOGLE_*` setting is blank. This is a push; a narrow
  pull of POA metric cells was added on 2026-12-07 (see that entry).

* **Creator scorecard with rebook verdict** — `GET
  /analytics/creators/{id}/scorecard` returns cross-campaign totals, both
  engagement rates, on-time delivery, org medians and a verdict
  (yes/maybe/no/insufficient_data) with reasons. It is shown on the
  influencer page and exportable as xlsx.

## 2026-07-29

* **Campaign ownership is a filter, not an access boundary** — Campaigns now
  carry an `owner_user_id` (Clerk user id) and the app has a global
  "All owners / <member> / Unassigned" scope selector. Every member of an org
  still sees every campaign; this answers "show me *my* numbers vs. the
  team's", not "hide my numbers from my teammates". There is deliberately no
  permission check on the filter and no private-campaign concept — adding one
  later means a `campaign_members` table, not a tweak to this.

  **Ownership is deliberately NOT denormalized onto child tables**, which
  reverses the reasoning behind the `org_id` denormalization in the
  2026-07-14 entry below. That decision was justified by `org_id` being
  immutable; ownership is not, so denormalizing it would mean rewriting every
  `CampaignInfluencer` / `Post` / `Deliverable` / `Metric` row whenever a
  campaign changes hands. Ownership lives on `Campaign` alone and the child
  rows are reached through it.

  This stays cheap because `analytics._ci_stats()` is the single chokepoint
  all four rankings (creators / cities / categories / campaigns) derive from —
  filtering the campaign set there scopes every ranking with no per-endpoint
  work. The dashboard, which aggregates client-side from four separate
  endpoints, narrows campaign-derived rows by id membership in the browser.

  **The influencer roster is explicitly exempt.** It's the shared master list
  the bulk-import feature exists to populate, so `/influencers` does not show
  the filter at all — `PageHeader` takes an opt-in `ownerFilter` flag rather
  than rendering it globally, since a visible control that silently does
  nothing is worse than no control. The dashboard's "Influencers" stat stays
  org-wide for the same reason (its hint already reads "In your creator
  database").

  Selection lives in a `?owner=` URL param, not React state: it survives
  refresh, makes a filtered view shareable, and needs no state library (the
  app has none). Sidebar nav links carry the param forward, without which the
  filter resets on every navigation and stops being "app-wide" in practice.
  `"unassigned"` is a first-class filter value for campaigns predating the
  column — existing rows were left unassigned rather than backfilled to
  whoever ran the migration. It required adding `CRUD.list(extra_where=...)`,
  because the existing `filters` dict reads `None` as "no filter" and so can't
  express `IS NULL`. Team member names come from Clerk's
  `useOrganization({ memberships: true })` — no roster endpoint of our own.

* **Gated private-beta onboarding — approval *is* organization creation** —
  Access is no longer self-serve. New flow: landing page → Clerk sign-up →
  a one-screen application form (`/apply`) → `/pending` → manual approval →
  app. This **reverses** the "users are forced into an org right after
  sign-up" part of the 2026-07-14 multi-tenancy decision below: a user now
  signs up with *no* organization and stays that way until approved.

  The gate needs no new enforcement code. `get_tenant` (`app/core/auth.py`)
  already 403s any request without an active org, and `api_router` applies it
  globally, so withholding the Clerk Organization until approval means a
  pending user can hold a valid session and still reach zero data. Approving
  someone = creating their org (named from the application's company field,
  with them as admin). Consequently **`/onboarding` is removed** — users no
  longer create their own workspaces, which also ends the org-sprawl risk of
  opening trials to the internet.

  `proxy.ts` becomes a three-way gate: `orgId` → app; no org +
  `publicMetadata.status === "pending"` → `/pending`; otherwise → `/apply`.
  This requires adding `publicMetadata` to the Clerk session-token claims
  (dashboard config), and must use `publicMetadata` rather than
  `unsafeMetadata`, which is browser-writable.

  **`BetaApplication` is the one model that does not use `OrgScopedMixin`** —
  an applicant has no org yet. It keys on `clerk_user_id` and is stamped with
  `org_id` at approval. Its route therefore cannot be mounted on `api_router`
  (which requires `get_tenant`); it hangs off `app` directly in `main.py` and
  depends only on `get_current_claims`. Referrer/UTM are captured on the row —
  with trial traffic arriving from the internet, channel attribution is worth
  more than any single form answer.

  Form: company name (required, becomes the org name), role, team size,
  current workflow, Instagram creators managed, and one free-text "what are
  you hoping this fixes" — the only question that distinguishes a real user
  from a curious one. Everything but company name is optional; one screen, not
  a wizard, so the "30 seconds" promise holds. No "rejected" status in v1 —
  unapproved applications simply stay pending.

  Approval runs as a CLI command in `app/cli.py` (which already exists for
  Heroku Scheduler) rather than an admin UI, and the approval email is sent by
  hand — no transactional-email provider is being added yet, and at private-
  beta volume a personal email is the point of collecting this context.

  Landing-page CTA changes from "Start free" to **"Join the Private Beta"**,
  backed by a line stating that teams are onboarded manually — otherwise the
  framing reads as "unfinished" rather than scarce. Deliberately a single CTA:
  no separate email-capture waitlist alongside sign-up, which would split
  conversion and create two pools of people to manage.

* **Team invitations use Clerk's prebuilt components** — Adding teammates to a
  workspace is `<OrganizationProfile />` on a `/settings/team` page plus
  `<OrganizationSwitcher hidePersonal>` in the sidebar. Invites, role changes,
  removal and the invitation emails are all Clerk's; no API work, since the
  backend only ever reads `org_id` off the token. Invitees land on
  `/sign-up?__clerk_ticket=…` (already a public route) with the org active, so
  they skip the application gate entirely — approval is per-workspace, not per
  person. Switching orgs must trigger a `router.refresh()`, or client-cached
  data from the previous org leaks into the new org's views.

## 2026-07-28

* **Public marketing landing page at `/`** — CCOS now has a marketing front
  door. `/` is a public, statically-rendered landing page (hero, before/after
  problem framing drawn from the Problem Statement above, four alternating
  feature sections with CSS-only product mocks, a "who it's for" section
  covering the three Target Users and their pain points, the design principles,
  the Excel in/out story, and a closing CTA). Primary CTA is self-serve
  sign-up; secondary is sign-in.

  This moved the app: **the dashboard is now `/dashboard`**, not `/`
  (`app/(app)/page.tsx` → `app/(app)/dashboard/page.tsx`). `proxy.ts` treats
  `/` as public but bounces signed-in users to `/dashboard` (or `/onboarding`
  when they have no active org), so the pitch never shows to someone who
  already owns the product. Sidebar nav, the onboarding
  `afterCreate/afterSelectOrganizationUrl`, and the Clerk
  `*_FALLBACK_REDIRECT_URL` values (`.env.local`, `.env.example`, `Dockerfile`
  ARGs, `docker-compose.yml`, `deploy.yml`) all point at `/dashboard`.

  Landing-page copy is deliberately positioned per Product Scope: campaign
  operations + influencer CRM + performance intelligence, explicitly **not**
  an influencer discovery / HypeAuditor alternative.

## 2026-07-27

Usability pass for the Marketing Manager persona — six fixes from a usability
audit, addressing daily-operations gaps:

* **Editable creator-in-campaign** — cost, status, "closed by" agency and
  remarks can now be edited after a creator is added (pencil action on the
  campaign creators table + Edit button on the creator page). Previously the
  only options were add or remove, so changing a negotiated cost or advancing
  the pipeline meant remove-and-re-add, losing history.
* **Creator-level revenue & conversions entry** — a "Results & conversions"
  card on the creator-in-campaign page enters revenue / installs / leads /
  bookings / purchases / impressions as manual CI-level metrics, so **ROAS,
  CPA and CPM finally populate**. Backed by `PUT /campaign-influencers/{id}/results`
  which upserts these and recomputes derived KPIs in one call.
* **Auto-recompute KPIs** — the manual "Recompute" buttons (campaign detail +
  Derived KPIs card) are gone. The engine now runs server-side on every input
  change: metric create/update/delete, post-metric sync, live-post delete, and
  creator cost edits all call `recompute_for_ci`. Deleting a post now also
  soft-deletes its metrics (`crud.remove` doesn't cascade from a Post), so
  stale views/likes no longer skew KPIs.
* **Attention signals** — overdue deliverables (past due, not posted/completed)
  show a red "Overdue" badge; a campaign whose committed spend exceeds budget
  flags "Over by ₹X"; campaign detail shows a "Needs attention" banner
  summarising both. New `isOverdue` helper + `destructive` badge variant.
* **Trustworthy soft-delete** — every delete handler now catches errors and
  alerts instead of rejecting unhandled (the optimistic row-removal only
  happens on success). Soft-deleted campaigns are recoverable: new
  `GET /campaigns/archived` + `POST /campaigns/{id}/restore` (cascade-restores
  creators/deliverables/posts/metrics) behind an "Archived" toggle with
  per-campaign Restore. `crud.py` uses `from __future__ import annotations` so
  the new `list[ModelT]` hints don't collide with the `CRUD.list` method name.
* **Instagram connection clarity** — Instagram is still admin-configured via
  env (`INSTAGRAM_*`), but the creator card now checks `/instagram/status`,
  hides Sync when disconnected, and shows a plain "Instagram isn't connected —
  ask your workspace admin; you can still enter numbers by hand" banner instead
  of raw backend jargon on failure.

## 2026-07-14

* **Authentication via Clerk** — The web app (`apps/web`) is gated behind
  Clerk. `proxy.ts` protects every route except `/sign-in` and `/sign-up`;
  unauthenticated visitors are redirected to sign-in. `ClerkProvider` wraps
  the app in `layout.tsx`, and a `UserButton` in the sidebar handles account
  management / sign-out. Linked to Clerk app `app_3GU4vWmTitBcuf1igYlhZebkbRx`
  (Creator Campaign OS). Production instance (`ins_3GUDSNjqRgnHkgsZSyLbngh8U74`)
  now live at `ccos.darylmicah.me`, deployed via the droplet's `.env` (build
  args for `NEXT_PUBLIC_CLERK_*`, runtime `CLERK_SECRET_KEY`). `/privacy-policy`
  and `/terms-of-service` are public routes, required for the Google OAuth
  consent screen, linked below the sign-in/sign-up forms.
* **Team-workspace isolation via Clerk Organizations** — Multi-tenancy will
  be modeled with Clerk Organizations, using `org_id` as the tenant key
  everywhere (denormalized onto child tables so scoping is a single `WHERE`,
  not a join chain). Users are forced into an org after sign-up — no
  "personal" ungrouped mode. Rollout is phased and non-destructive: add
  `org_id` nullable → backfill existing rows into one default org → set
  `NOT NULL`. The Next BFF's static `next.config.ts` rewrite must become a
  Route Handler (`app/api/v1/[...path]/route.ts`) in this work, since static
  rewrites can't attach a per-request token — this is the main architectural
  change, alongside auditing every route/service for cross-tenant leaks.
  Full phase breakdown tracked in the task list (Phase 0–7: Clerk config →
  data model/migration → API auth → BFF identity propagation → query
  scoping → background jobs → frontend org UX → verification).

## 2026-06-16

* **Live post insights** — Users can paste the link of a live post (the
  result of a campaign) and view/record per-post insight metrics
  (likes, comments, engagement_rate, views). Modeled as a `Post` entity
  with metrics scoped via `post_id` on the generic Metric table. Manual
  entry first; collectors enrich later.
* **Readable Excel export** — Reports must stay mapped to a clean,
  readable Excel format mirroring teams' existing columns, so adopting
  CCOS does not force abandoning the spreadsheet workflow. Full
  migration off spreadsheets is long-term vision only.
* **Google Sheets phasing** — (1) CSV/Excel import-export now,
  (2) one-way Google Sheet → dashboard sync next, (3) full two-way sync
  long term.
* **Backend foundation built** — Monorepo scaffolded (`apps/`, `packages/`,
  `workers/`). FastAPI backend stands up with async SQLAlchemy 2.0 +
  asyncpg, Alembic migrations, and full Phase 1 CRUD for all 7 entities
  (Campaign, Influencer, CampaignInfluencer, Deliverable, Post, Insight,
  Metric). UUID PKs, soft delete, and source-attributed metrics all in
  place. Local Postgres runs on host port **5433** (host 5432 was taken);
  backend pinned to **Python 3.12** via `uv`.
* **Phase 1 frontend built** — Next.js 16 + Tailwind v4 + TanStack Table.
  Dashboard (KPI cards + spend chart), Campaigns (list, create, detail
  with creator roster), Influencers (list, create, cross-campaign detail).
* **Live-post insights UI** — Creator-in-campaign page
  (`/campaigns/[id]/creators/[ciId]`) to manage deliverables, paste live
  post links, and record per-post insight metrics.
* **CSV/Excel import-export shipped** — `GET /export/campaigns/{id}`
  streams a readable .xlsx (Summary, Deliverables, Posts, Metrics sheets,
  insights pivoted to columns); `POST /import/influencers` bulk-loads
  creators from CSV/Excel with header aliasing. (Integration phase 1.)
* **Metric engine shipped (Phase 2)** — engagement_rate, CPV, CPM, CPA,
  ROAS computed from entered metrics, stored as `source=calculated`,
  upserted in place. Manual entries of the same name always win. Recompute
  per campaign-influencer and per campaign; surfaced as a Derived KPIs card.
* **Analytics shipped (Phase 6)** — `/analytics/*` aggregates spend,
  revenue, ROAS, CPV, engagement across campaigns by creator, city,
  category, and campaign; flags repeat-collaboration candidates. Frontend
  Analytics page with highlight cards + ranking tables.
* **Full-stack Docker** — Dockerfiles for backend + frontend and a
  docker-compose that runs db + api + web (originally also redis; superseded). (Web image build is
  network-bound on first native-binary pull; verification deferred.)
* **Instagram requires login (Phase 3)** — collector uses **instagrapi**
  (switched from Instaloader, whose password login Instagram blocks with
  "Unexpected null login result"). Session-based **Connect Instagram** flow
  with two methods: a browser **sessionid** cookie (recommended/reliable)
  and username/password. Only the session is persisted, never the password.
  Syncing while disconnected returns 409 so the UI prompts login. Profile
  stats stored as influencer-scoped metrics (each sync a timestamped
  snapshot).
* **Agencies & "closed by" (per campaign)** — new Agency entity;
  `CampaignInfluencer.agency_id` records who sourced each creator (null =
  in-house). Per-campaign, not on the master influencer, since agency
  rosters vary by campaign. Roster import (`POST /campaigns/{id}/import-roster`)
  ingests an agency's creator Excel (name/contact/handle): match by
  handle→name, auto-create new influencers, link to the campaign under the
  agency, idempotent. "Closed by" shows in the creators table + export.
* **Three Excel extracts (Phase 7, from the master sheet)** — modeled on the
  Pronto "Supply Sheet" the product was inspired by: (1) campaign-wise
  **creators** (`/export/campaigns/{id}/creators`), (2) campaign-wise
  **posts** (`/export/campaigns/{id}/posts`), (3) overall **campaigns
  tracker** (`/export/tracker`, one row per campaign with aggregated funnel:
  counts summed, rates/derived averaged, revenue + ROAS). Funnel metrics
  (leads, calls, walk-ins, etc.) appear as dynamic columns once tracked.
  Buttons: Creators/Posts on campaign detail, Tracker on campaigns list.
* **POA - Supply single-sheet export (primary)** — the main campaign export
  button now produces a single "POA - Supply" sheet
  (`/export/campaigns/{id}/poa`), one row per live post, matching the
  marketing team's master tracker layout (Live Month, Platform, Content Type,
  Agency, Creator, Profile, City, Language, Amount Paid, Live/Payment status,
  Video Live Link, Views, Comments, Likes, Shares, ER %, Actual CPV,
  Performance cuts, Leads Generated). CPV is computed per post as cost/views.
  Untracked columns (payment status, shares, performance cuts, leads) are kept
  as blank placeholders to preserve the familiar layout. The earlier
  per-creator and per-post extracts moved from the page header down beside
  their own table cards.
* **Creators table trimmed to CPV + ER** — the per-creator metrics table on
  campaign detail now shows only Actual CPV and ER; the other KPIs (views,
  reach, cpm, cpa, roas, installs, leads, bookings, purchases, revenue) were
  dropped because they never populate in practice.
* **Auto post metrics (Phase 3)** — adding an Instagram live post link
  auto-fetches its likes, comments, views (reels), stored as post-scoped
  metrics (idempotent re-sync). **Shares & reposts are not exposed by
  Instagram's API**, so they can't be collected automatically.
* **Two engagement rates** — `engagement_rate` = (likes+comments)/**followers**
  ×100 (the standard, always low for mega accounts ~0.2%), and
  `engagement_rate_reach` = (likes+comments)/**views**×100 for video/reels
  (~3.5%, matching tools like HypeAuditor which divide by reach, not
  followers). Shown side by side as "ER (followers)" and "ER (reach)" at
  both post and influencer level. Reach-ER is only available where Instagram
  exposes a view count (videos/reels), not photos.
* **Historical tracking shipped (Phase 5)** — (superseded: Celery/beat replaced by
  Heroku Scheduler running `app.cli`) daily Instagram snapshot and a recompute task; a trends
  endpoint powers a growth-over-time chart on the influencer page. Metrics
  generalized to optionally scope to an influencer (snapshot store).
* **AI insights via Groq (Phase 8)** — Natural-language insights and
  budget recommendations are generated by **Groq** (not Claude — chosen by
  the user), default model `llama-3.3-70b-versatile`, configured via
  `GROQ_API_KEY`. Disabled with a clear message when no key is set.
* **Architecture decision** — Keep FastAPI as the core backend (Instagram
  collection is Python-only). A Next.js BFF + Better Auth was considered and
  deferred; superseded: Clerk auth plus a Next BFF proxy shipped.
* **Brand palette revised (2026-06-19)** — blues with warm accents
  (replaces the earlier warm neutrals, then a brief soft-green trial):
  * Sky `#8ecae6` — secondary surfaces, badges, active nav pill
  * Teal `#219ebc` — focus rings, chart series, accent
  * Navy `#023047` — primary buttons, body text/foreground
  * Amber `#ffb703` / Orange `#fb8500` — warm pop accents

  Wired into the Tailwind v4 design tokens in `apps/web/src/app/globals.css`
  (also exposed as `bg-sky` / `bg-teal` / `bg-navy` / `bg-amber` /
  `bg-orange` utilities). The app stays light: faint sky-white background,
  pale-sky sidebar; Navy carries the dark primary buttons and text.

* **Deliverable auto-completes on linked post (2026-06-20)** — When a live
  post is created/updated/synced with a `deliverable_id`, the deliverable
  flips `pending → posted` and inherits the post's date as `posted_date`
  (a `completed` deliverable is never downgraded). Implemented in the posts
  route via `_mark_deliverable_posted`.

* **Creator-table KPIs roll up post metrics (2026-06-20)** — The campaign
  creators table now aggregates post-scoped metrics (counts summed,
  rates preferring a CI-level value else averaged), so a synced reel's
  views/ER show without a manual recompute. Also fixed the derived-metric
  engine to fall back to the influencer's latest `followers` snapshot when
  computing CI-level `engagement_rate` (followers are influencer-scoped, so
  the engine previously found none and skipped ER).

* **Engagement rates fold in manual shares (2026-06-20)** — Instagram's API
  omits shares, so total engagement is `likes + comments + shares` and **both**
  rates use it: `engagement_rate = engagement / followers × 100` and
  `engagement_rate_reach = engagement / views × 100`. Recomputed whenever a
  post's shares/likes/comments/views change (manual entry or IG sync), owned
  centrally by `metric_engine.recompute_post_engagement` as a single
  `source=calculated` row per rate per post; a manually-entered rate override
  always wins. The CI-level engine (`compute_derived`) likewise adds
  `avg_shares` to its `engagement_rate` numerator for consistency.
* **Docs refreshed to the shipped stack (2026-11-29)** — Current stack is
  Clerk auth + org tenancy, in-process jobs run by Heroku Scheduler
  (`app.cli`), Heroku container deploy, instagrapi. Earlier entries and
  sections naming Redis, Celery, Better Auth, Vercel, Railway or Instaloader
  are superseded.

---

# Development Workflow with Codex

Repository Structure:

```text
apps/
    web/
    api/

packages/
    ui/
    types/
    config/

workers/
    collector/
    metrics/
```

Approach:

1. Build schema first.
2. Generate SQLAlchemy models.
3. Build APIs.
4. Build frontend tables.
5. Add metric engine.
6. Add collectors.
7. Add analytics.

Codex should be used for:

* model generation
* CRUD APIs
* migrations
* table components
* charts
* background jobs

Avoid excessive abstractions.

Prefer:

* explicit models
* simple service layers
* typed DTOs
* modular architecture

---

# Long-Term Vision

Become a Creator Campaign Operating System.

Replacing:

* Google Sheets
* scattered notes
* manual reports

With:

* campaign intelligence
* creator CRM
* historical knowledge
* automated analytics
* AI-assisted decisions
