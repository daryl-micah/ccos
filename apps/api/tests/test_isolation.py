from decimal import Decimal

import pytest
import pytest_asyncio

from app.api.routes import instagram as ig_routes
from tests.conftest import ORG_A, ORG_B

API = "/api/v1"


@pytest.fixture(autouse=True)
def _reset_cooldown():
    ig_routes._last_run.clear()


async def test_org_b_cannot_see_org_a_rows(client, as_org):
    camp = (await client.post(f"{API}/campaigns", json={"name": "A camp"})).json()
    inf = (await client.post(f"{API}/influencers", json={"name": "A inf"})).json()

    as_org(ORG_B)
    for kind, obj in (("campaigns", camp), ("influencers", inf)):
        url = f"{API}/{kind}/{obj['id']}"
        assert (await client.get(url)).status_code == 404
        assert (await client.patch(url, json={"name": "x"})).status_code == 404
        assert (await client.delete(url)).status_code == 404
        assert (await client.get(f"{API}/{kind}")).json() == []


async def _post(client, path, body):
    r = await client.post(f"{API}/{path}", json=body)
    assert r.status_code == 201, r.text
    return r.json()


@pytest_asyncio.fixture
async def world(client):
    """One org-A row of every kind, linked together."""
    c = await _post(client, "campaigns", {"name": "A camp"})
    i = await _post(client, "influencers", {"name": "A inf"})
    ag = await _post(client, "agencies", {"name": "A agency"})
    ci = await _post(
        client,
        "campaign-influencers",
        {"campaign_id": c["id"], "influencer_id": i["id"], "cost": "1000.00"},
    )
    d = await _post(client, "deliverables", {"campaign_influencer_id": ci["id"], "type": "reel"})
    p = await _post(
        client,
        "posts",
        {"campaign_influencer_id": ci["id"], "deliverable_id": d["id"], "url": "https://x/p"},
    )
    m = await _post(
        client,
        "metrics",
        {
            "campaign_influencer_id": ci["id"],
            "post_id": p["id"],
            "metric_name": "views",
            "metric_value": "100",
        },
    )
    ins = await _post(client, "insights", {"campaign_influencer_id": ci["id"], "note": "n"})
    pay = await _post(client, "payments", {"campaign_influencer_id": ci["id"], "amount": "500"})
    return {
        "campaign": c,
        "influencer": i,
        "agency": ag,
        "ci": ci,
        "deliverable": d,
        "post": p,
        "metric": m,
        "insight": ins,
        "payment": pay,
    }


# (world key, route, PATCH body, has GET /{id})
RESOURCES = [
    ("ci", "campaign-influencers", {"cost": "1.00"}, True),
    ("deliverable", "deliverables", {"quantity": 9}, True),
    ("post", "posts", {"notes": "x"}, True),
    ("metric", "metrics", {"metric_value": "1"}, True),
    ("insight", "insights", {"note": "x"}, True),
    ("agency", "agencies", {"name": "x"}, False),
    ("payment", "payments", {"notes": "x"}, False),
]


@pytest.mark.parametrize(("key", "route", "patch", "has_get"), RESOURCES)
async def test_org_b_blocked_on_org_a_child_rows(client, as_org, world, key, route, patch, has_get):
    row = world[key]
    url = f"{API}/{route}/{row['id']}"
    as_org(ORG_B)
    assert (await client.get(f"{API}/{route}")).json() == []
    if has_get:
        assert (await client.get(url)).status_code == 404
    assert (await client.patch(url, json=patch)).status_code == 404
    assert (await client.delete(url)).status_code == 404
    # Org A still has it (metrics also lists the calculated rows the manual one triggers).
    as_org(ORG_A)
    assert row["id"] in [r["id"] for r in (await client.get(f"{API}/{route}")).json()]


# POST path -> body builder; every referenced parent belongs to org A.
INJECTIONS = {
    "ci-campaign": (
        "campaign-influencers",
        lambda w, b: {"campaign_id": w["campaign"]["id"], "influencer_id": b["inf"]},
    ),
    "ci-influencer": (
        "campaign-influencers",
        lambda w, b: {"campaign_id": b["camp"], "influencer_id": w["influencer"]["id"]},
    ),
    "ci-agency": (
        "campaign-influencers",
        lambda w, b: {
            "campaign_id": b["camp"],
            "influencer_id": b["inf"],
            "agency_id": w["agency"]["id"],
        },
    ),
    "deliverable-ci": (
        "deliverables",
        lambda w, b: {"campaign_influencer_id": w["ci"]["id"], "type": "reel"},
    ),
    "post-ci": ("posts", lambda w, b: {"campaign_influencer_id": w["ci"]["id"], "url": "u"}),
    "post-deliverable": (
        "posts",
        lambda w, b: {
            "campaign_influencer_id": b["ci"],
            "deliverable_id": w["deliverable"]["id"],
            "url": "u",
        },
    ),
    "metric-ci": (
        "metrics",
        lambda w, b: {
            "campaign_influencer_id": w["ci"]["id"],
            "metric_name": "views",
            "metric_value": "1",
        },
    ),
    "metric-influencer": (
        "metrics",
        lambda w, b: {
            "influencer_id": w["influencer"]["id"],
            "metric_name": "views",
            "metric_value": "1",
        },
    ),
    "metric-post": (
        "metrics",
        lambda w, b: {"post_id": w["post"]["id"], "metric_name": "views", "metric_value": "1"},
    ),
    "insight-ci": ("insights", lambda w, b: {"campaign_influencer_id": w["ci"]["id"], "note": "n"}),
    "payment-ci": (
        "payments",
        lambda w, b: {"campaign_influencer_id": w["ci"]["id"], "amount": "1"},
    ),
}


@pytest.mark.parametrize("name", INJECTIONS)
async def test_org_b_cannot_attach_to_org_a_parent(client, as_org, world, name):
    route, build = INJECTIONS[name]
    as_org(ORG_B)
    camp = await _post(client, "campaigns", {"name": "B camp"})
    inf = await _post(client, "influencers", {"name": "B inf"})
    ci = await _post(
        client, "campaign-influencers", {"campaign_id": camp["id"], "influencer_id": inf["id"]}
    )
    body = build(world, {"camp": camp["id"], "inf": inf["id"], "ci": ci["id"]})
    assert (await client.post(f"{API}/{route}", json=body)).status_code == 404


async def test_org_b_cannot_repoint_to_org_a_parent(client, as_org, world):
    as_org(ORG_B)
    camp = await _post(client, "campaigns", {"name": "B camp"})
    inf = await _post(client, "influencers", {"name": "B inf"})
    ci = await _post(
        client, "campaign-influencers", {"campaign_id": camp["id"], "influencer_id": inf["id"]}
    )
    post = await _post(client, "posts", {"campaign_influencer_id": ci["id"], "url": "u"})
    r = await client.patch(
        f"{API}/posts/{post['id']}", json={"deliverable_id": world["deliverable"]["id"]}
    )
    assert r.status_code == 404
    r = await client.patch(
        f"{API}/campaign-influencers/{ci['id']}", json={"agency_id": world["agency"]["id"]}
    )
    assert r.status_code == 404


async def test_org_b_action_endpoints_404_on_org_a_rows(client, as_org, world):
    ci, camp, inf = world["ci"]["id"], world["campaign"]["id"], world["influencer"]["id"]
    as_org(ORG_B)
    calls = [
        ("post", f"campaign-influencers/{ci}/recompute-metrics", None),
        ("put", f"campaign-influencers/{ci}/results", {"revenue": "1"}),
        ("post", f"campaigns/{camp}/recompute-metrics", None),
        ("post", f"posts/{world['post']['id']}/sync-metrics", None),
        ("post", f"campaigns/{camp}/share-links", {}),
        ("get", f"campaigns/{camp}/share-links", None),
        ("get", f"influencers/{inf}/trends", None),
        ("get", f"analytics/creators/{inf}/scorecard", None),
        ("get", f"export/campaigns/{camp}", None),
        ("get", f"export/campaigns/{camp}/poa", None),
        ("get", f"export/campaigns/{camp}/creators", None),
        ("get", f"export/campaigns/{camp}/posts", None),
        ("get", f"export/creators/{inf}/scorecard", None),
        ("get", f"payments/tds-suggestion?campaign_influencer_id={ci}&amount=100", None),
    ]
    for method, path, body in calls:
        r = await client.request(method.upper(), f"{API}/{path}", json=body)
        assert r.status_code == 404, (method, path, r.status_code, r.text[:200])


async def test_org_b_aggregates_exclude_org_a_data(client, as_org, world):
    ci = world["ci"]["id"]
    # Org A: a paid payment so FY totals / payouts are non-trivial.
    await _post(
        client,
        "payments",
        {
            "campaign_influencer_id": ci,
            "amount": "700",
            "status": "paid",
            "paid_on": "2026-04-10",
            "mode": "upi",
        },
    )
    as_org(ORG_A)
    assert (await client.get(f"{API}/analytics/creators")).json() != []  # sanity: A sees data
    as_org(ORG_B)
    for path in ("creators", "cities", "categories", "campaigns"):
        assert (await client.get(f"{API}/analytics/{path}")).json() == [], path
    po = (await client.get(f"{API}/analytics/pending-payouts")).json()
    assert Decimal(po["pending"] if "pending" in po else "0") == 0, po
    assert all(Decimal(str(v)) == 0 for v in po.values() if isinstance(v, str)), po
    summ = (await client.get(f"{API}/payments/summary")).json()
    assert summ["rows"] == []
    assert (await client.get(f"{API}/payments/ci-status")).json() == []
    csv = await client.get(f"{API}/export/payments.csv?fy=2026-27")
    assert csv.status_code == 200 and "700" not in csv.text and "A inf" not in csv.text
    tracker = await client.get(f"{API}/export/tracker?format=csv")
    assert "A camp" not in tracker.text


async def test_collect_now_scoped_to_caller_org_with_cooldown(client, as_org, monkeypatch):
    seen = []

    async def fake(org_id=None):
        seen.append(org_id)

    monkeypatch.setattr(ig_routes, "collect_all_instagram", fake)
    as_org(ORG_B)
    assert (await client.post(f"{API}/instagram/collect-now")).status_code == 200
    assert seen == ["org_b"]
    again = await client.post(f"{API}/instagram/collect-now")
    assert again.status_code == 429
    assert "retry-after" in again.headers
