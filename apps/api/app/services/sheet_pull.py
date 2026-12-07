"""One-way Sheet -> CCOS pull of POA metric cells (views/comments/likes/shares).

Only the metric columns are read; rows are matched by the leading "CCOS ID" (post id) column
that push writes. Values land as ``source=sheet`` Metric rows (one per post+name, upserted).
Manual / instagram_api values are never overwritten. Sheet content is untrusted input.
"""

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampaignInfluencer, Metric, Post, SheetExport
from app.models.enums import MetricSource
from app.services import metric_engine
from app.services.google_sheets import ID_HEADER, SheetsError

# POA column header -> Metric name. Money/payments/derived columns are deliberately absent.
PULLABLE = {"Views": "views", "Comments": "comments", "Likes": "likes", "Shares": "shares"}
PROTECTED = (MetricSource.MANUAL, MetricSource.INSTAGRAM_API)


def _number(cell) -> Decimal | None:
    if isinstance(cell, bool) or cell is None:
        return None
    try:
        d = Decimal(str(cell).strip())
    except InvalidOperation:
        return None
    return d.quantize(Decimal("0.0001")) if d.is_finite() and 0 <= d < Decimal(10) ** 14 else None


async def pull(
    db: AsyncSession, org_id: str, export: SheetExport, values: list[list]
) -> dict[str, int]:
    counts = {"updated": 0, "skipped_manual": 0, "skipped_invalid": 0, "unmatched": 0}
    header = [str(h).strip() for h in values[0]] if values else []
    if ID_HEADER not in header:
        raise SheetsError("This sheet has no CCOS ID column. Push to the sheet again first.")
    id_col = header.index(ID_HEADER)
    cols = {header.index(h): n for h, n in PULLABLE.items() if h in header}

    parsed: dict[uuid.UUID, list[list]] = defaultdict(list)
    for row in values[1:]:
        raw = str(row[id_col]).strip() if len(row) > id_col else ""
        if not raw:
            continue  # placeholder row (creator without a live post)
        try:
            parsed[uuid.UUID(raw)].append(row)
        except ValueError:
            counts["unmatched"] += 1

    # Posts of this org in this export's campaign; anything else is unmatched.
    posts = {
        p.id: p
        for p in await db.scalars(
            select(Post)
            .join(CampaignInfluencer, CampaignInfluencer.id == Post.campaign_influencer_id)
            .where(
                Post.id.in_(list(parsed) or [uuid.uuid4()]),
                Post.org_id == org_id,
                Post.deleted_at.is_(None),
                CampaignInfluencer.campaign_id == export.target_id,
            )
        )
    }
    metrics: dict[tuple[uuid.UUID, str], list[Metric]] = defaultdict(list)
    for m in await db.scalars(
        select(Metric).where(
            Metric.post_id.in_(list(posts) or [uuid.uuid4()]),
            Metric.metric_name.in_(PULLABLE.values()),
            Metric.org_id == org_id,
            Metric.deleted_at.is_(None),
        )
    ):
        metrics[(m.post_id, m.metric_name)].append(m)

    touched: set[uuid.UUID] = set()
    for pid, rows in parsed.items():
        post = posts.get(pid)
        if post is None:
            counts["unmatched"] += len(rows)
            continue
        row = rows[-1]  # duplicated id: last row wins
        counts["unmatched"] += len(rows) - 1
        for col, name in cols.items():
            cell = row[col] if len(row) > col else None
            if cell is None or str(cell).strip() == "":
                continue  # blank = no opinion, not an error
            value = _number(cell)
            if value is None:
                counts["skipped_invalid"] += 1
                continue
            existing = metrics.get((pid, name), [])
            winner = metric_engine.pick(existing)
            if winner is not None and Decimal(winner.metric_value) == value:
                continue  # unchanged since the push
            if winner is not None and winner.source in PROTECTED:
                counts["skipped_manual"] += 1
                continue
            mine = next((m for m in existing if m.source == MetricSource.SHEET), None)
            if mine is None:
                db.add(
                    Metric(
                        campaign_influencer_id=post.campaign_influencer_id,
                        post_id=pid,
                        metric_name=name,
                        metric_value=value,
                        source=MetricSource.SHEET,
                        org_id=org_id,
                    )
                )
            else:
                mine.metric_value, mine.captured_at = value, datetime.now(UTC)
            counts["updated"] += 1
            touched.add(pid)
    await db.flush()

    for pid in touched:
        await metric_engine.recompute_post_engagement(db, pid, org_id)
    for ci_id in {posts[p].campaign_influencer_id for p in touched}:
        await metric_engine.recompute_for_ci_id(db, ci_id, org_id)
    return counts
