import pytest

from app import tasks
from app.models import Campaign, CampaignInfluencer, Influencer, Metric
from app.models.enums import MetricSource
from app.services import instagram


async def test_recompute_all_metrics_writes_metrics(session_factory):
    async with session_factory() as db:
        camp = Campaign(name="c", org_id="org_a")
        inf = Influencer(name="i", org_id="org_a")
        db.add_all([camp, inf])
        await db.flush()
        ci = CampaignInfluencer(campaign_id=camp.id, influencer_id=inf.id, cost=100, org_id="org_a")
        db.add(ci)
        await db.flush()
        db.add(
            Metric(
                campaign_influencer_id=ci.id,
                metric_name="views",
                metric_value=1000,
                source=MetricSource.MANUAL,
                org_id="org_a",
            )
        )
        await db.commit()

    result = await tasks.recompute_all_metrics()
    assert result["updated"] > 0 and result["failed"] == 0


@pytest.mark.parametrize("org_filter", [None, "org_a"])
async def test_instagram_snapshot_survives_one_failure(session_factory, monkeypatch, org_filter):
    async with session_factory() as db:
        db.add_all(
            [
                Influencer(name="ok", instagram_username="ok_user", org_id="org_a"),
                Influencer(name="boom", instagram_username="boom_user", org_id="org_a"),
                Influencer(name="other", instagram_username="other_user", org_id="org_b"),
            ]
        )
        await db.commit()

    def fake_fetch(handle):
        if handle == "boom_user":
            raise RuntimeError("kaboom")
        return handle

    stored = []

    async def fake_store(db, inf, profile):
        stored.append(inf.instagram_username)
        return []

    monkeypatch.setattr(instagram, "fetch_profile", fake_fetch)
    monkeypatch.setattr(instagram, "store_profile_metrics", fake_store)

    result = await tasks.collect_all_instagram(org_id=org_filter)
    if org_filter:
        assert result == {"synced": 1, "failed": 1, "skipped": 0}
        assert stored == ["ok_user"]
    else:
        assert result == {"synced": 2, "failed": 1, "skipped": 0}
        assert sorted(stored) == ["ok_user", "other_user"]
