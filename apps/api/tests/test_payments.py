import asyncio
import logging
from datetime import date, timedelta

from sqlalchemy import text

from app.core.auth import Tenant
from tests.conftest import ORG_B

API = "/api/v1"
MEMBER_A = Tenant(user_id="user_m", org_id="org_a", org_role="org:member")
PAN = "ABCDE1234F"


async def make_ci(client, cost="100000.00", status="confirmed", owner=None):
    camp = {"name": "Camp"} | ({"owner_user_id": owner} if owner else {})
    c = (await client.post(f"{API}/campaigns", json=camp)).json()
    i = (await client.post(f"{API}/influencers", json={"name": "Asha"})).json()
    body = {"campaign_id": c["id"], "influencer_id": i["id"], "cost": cost, "status": status}
    ci = (await client.post(f"{API}/campaign-influencers", json=body)).json()
    return ci


async def pay(client, ci, amount, **kw):
    body = {"campaign_influencer_id": ci["id"], "amount": amount} | kw
    r = await client.post(f"{API}/payments", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def paid(on, **kw):
    return {"status": "paid", "paid_on": on, "mode": "upi"} | kw


async def test_instalments_status_and_exact_amounts(client):
    ci = await make_ci(client)
    p1 = await pay(client, ci, "33333.33", **paid("2026-03-31"))
    await pay(client, ci, "20000.00", due_date="2026-05-01")
    assert p1["amount"] == "33333.33"
    assert p1["influencer_id"] == ci["influencer_id"]

    [s] = (await client.get(f"{API}/payments/ci-status?campaign_id={ci['campaign_id']}")).json()
    assert s["agreed"] == "100000.00"
    assert (s["paid"], s["scheduled"], s["unplanned"]) == ("33333.33", "20000.00", "46666.67")
    assert s["status"] == "partial"


async def test_validation(client):
    ci = await make_ci(client)
    base = {"campaign_influencer_id": ci["id"]}
    for body in (
        {"amount": "0"},
        {"amount": "-5"},
        {"amount": "100", "status": "paid", "mode": "upi"},  # no paid_on
        {"amount": "100", "status": "paid", "paid_on": "2026-04-01"},  # no mode
        {"amount": "100", "tds_amount": "101"},
        {"amount": "100.001"},
    ):
        assert (await client.post(f"{API}/payments", json=base | body)).status_code == 422, body
    p = await pay(client, ci, "100")
    r = await client.patch(f"{API}/payments/{p['id']}", json={"status": "paid"})
    assert r.status_code == 422
    r = await client.patch(f"{API}/payments/{p['id']}", json=paid("2026-04-02"))
    assert r.status_code == 200 and r.json()["status"] == "paid"


async def test_paid_cannot_be_deleted_until_cancelled(client):
    ci = await make_ci(client)
    p = await pay(client, ci, "500", **paid("2026-04-02"))
    url = f"{API}/payments/{p['id']}"
    assert (await client.delete(url)).status_code == 409
    assert (await client.patch(url, json={"status": "cancelled"})).status_code == 200
    assert (await client.delete(url)).status_code == 204
    assert (await client.get(f"{API}/payments")).json() == []


async def test_influencer_id_from_client_is_ignored(client):
    ci = await make_ci(client)
    other = (await client.post(f"{API}/influencers", json={"name": "Other"})).json()
    p = await pay(client, ci, "100", influencer_id=other["id"])
    assert p["influencer_id"] == ci["influencer_id"]


async def test_cross_org_isolation(client, as_org):
    ci = await make_ci(client)
    p = await pay(client, ci, "60000", **paid("2026-04-10"))
    await pay(client, ci, "1000", due_date="2020-01-01")

    as_org(ORG_B)
    url = f"{API}/payments/{p['id']}"
    assert (await client.patch(url, json={"notes": "x"})).status_code == 404
    assert (await client.delete(url)).status_code == 404
    assert (await client.get(f"{API}/payments")).json() == []
    r = await client.post(f"{API}/payments", json={"campaign_influencer_id": ci["id"], "amount": 1})
    assert r.status_code == 404
    r = await client.get(
        f"{API}/payments/tds-suggestion?campaign_influencer_id={ci['id']}&amount=1"
    )
    assert r.status_code == 404
    assert (await client.get(f"{API}/payments/ci-status")).json() == []
    summary = (await client.get(f"{API}/payments/summary")).json()
    assert summary["rows"] == [] and summary["pending"]["amount"] == "0.00"
    pending = (await client.get(f"{API}/analytics/pending-payouts")).json()
    assert pending["amount"] == "0.00" and pending["creators"] == 0
    csv = (await client.get(f"{API}/export/payments.csv?fy=2026-27")).content.decode("utf-8-sig")
    assert csv.count("\n") == 1  # header only


async def test_soft_delete_cascades_to_payments(client):
    ci = await make_ci(client)
    await pay(client, ci, "1000", **paid("2026-04-10"))
    assert len((await client.get(f"{API}/payments/summary?fy=2026-27")).json()["rows"]) == 1
    assert (await client.delete(f"{API}/campaigns/{ci['campaign_id']}")).status_code == 204
    assert (await client.get(f"{API}/payments")).json() == []
    assert (await client.get(f"{API}/payments/summary?fy=2026-27")).json()["rows"] == []
    # Restoring the campaign brings its payments back.
    assert (await client.post(f"{API}/campaigns/{ci['campaign_id']}/restore")).status_code == 200
    assert len((await client.get(f"{API}/payments")).json()) == 1

    ci2 = await make_ci(client)
    await pay(client, ci2, "1000")
    assert (await client.delete(f"{API}/influencers/{ci2['influencer_id']}")).status_code == 204
    assert (await client.get(f"{API}/payments?influencer_id={ci2['influencer_id']}")).json() == []


async def test_member_role_guard(client, as_org):
    ci = await make_ci(client)
    p = await pay(client, ci, "100")
    as_org(MEMBER_A)
    for method, url, body in (
        ("POST", f"{API}/payments", {"campaign_influencer_id": ci["id"], "amount": "1"}),
        ("PATCH", f"{API}/payments/{p['id']}", {"notes": "x"}),
        ("DELETE", f"{API}/payments/{p['id']}", None),
        ("GET", f"{API}/payments", None),
        ("GET", f"{API}/payments/tds-suggestion?campaign_influencer_id={ci['id']}&amount=1", None),
        ("GET", f"{API}/export/payments.csv", None),
        ("PATCH", f"{API}/influencers/{ci['influencer_id']}/tax", {"pan": PAN}),
    ):
        r = await client.request(method, url, json=body)
        assert r.status_code == 403, (method, url)
    # Members still read totals.
    assert (await client.get(f"{API}/payments/summary")).status_code == 200
    assert (await client.get(f"{API}/payments/ci-status")).status_code == 200


async def test_pan_never_stored_or_echoed(client, db, caplog):
    caplog.set_level(logging.DEBUG)
    ci = await make_ci(client)
    url = f"{API}/influencers/{ci['influencer_id']}/tax"

    bad = await client.patch(url, json={"pan": "ABCDE12345"})
    assert bad.status_code == 422 and "ABCDE12345" not in bad.text

    # A GSTIN embeds its holder's PAN (chars 3-12), so use one for a different
    # PAN here to prove the PAN field itself is never stored.
    gstin = "27PQRST9876K1Z5"
    r = await client.patch(url, json={"pan": PAN.lower(), "gstin": gstin.lower()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["pan_last4"], body["pan_status"], body["gstin"]) == ("234F", "provided", gstin)
    assert PAN not in r.text
    r = await client.patch(url, json={"pan_verified": True})
    assert r.json()["pan_status"] == "verified"
    assert (await client.patch(url, json={"gstin": "99XXXXX"})).status_code == 422

    dump = (await db.execute(text("SELECT row_to_json(i)::text FROM influencers i"))).scalar()
    assert PAN not in dump and "ABCDE" not in dump
    assert PAN not in caplog.text and PAN.lower() not in caplog.text

    r = await client.patch(url, json={"pan": None})
    assert (r.json()["pan_last4"], r.json()["pan_status"]) == (None, "missing")


async def test_tds_suggestion_uses_fy_history(client):
    ci = await make_ci(client)
    inf = ci["influencer_id"]
    await client.patch(f"{API}/influencers/{inf}/tax", json={"pan": PAN})
    # Paid in FY 2025-26: must not count towards FY 2026-27's threshold.
    await pay(client, ci, "45000", **paid("2026-03-31"))
    await pay(client, ci, "30000", **paid("2026-04-01"))
    q = f"{API}/payments/tds-suggestion?campaign_influencer_id={ci['id']}"
    s = (await client.get(f"{q}&amount=15000&paid_on=2026-04-02")).json()
    assert s["amount"] == "0.00" and s["fy"] == "FY 2026-27"
    s = (await client.get(f"{q}&amount=25000&paid_on=2026-04-02")).json()
    assert (s["section"], s["base"], s["amount"]) == ("194J", "55000.00", "5500.00")
    assert "verify with your CA" in s["caveat"]
    # Barter accumulates separately.
    s = (await client.get(f"{q}&amount=25000&paid_on=2026-04-02&kind=barter")).json()
    assert (s["section"], s["amount"]) == ("194R", "2500.00")


async def test_summary_by_fy(client):
    ci = await make_ci(client)
    await pay(client, ci, "1000.50", **paid("2026-03-31", tds_amount="100.05"))
    await pay(client, ci, "2000", **paid("2026-04-01"))
    rows = (await client.get(f"{API}/payments/summary?influencer_id={ci['influencer_id']}")).json()[
        "rows"
    ]
    assert [(r["fy"], r["gross"], r["tds"], r["net"]) for r in rows] == [
        ("FY 2026-27", "2000.00", "0.00", "2000.00"),
        ("FY 2025-26", "1000.50", "100.05", "900.45"),
    ]
    assert (await client.get(f"{API}/payments/summary?fy=2026-28")).status_code == 422


async def test_pending_payouts_owner_filter_and_overdue(client):
    mine = await make_ci(client, cost="10000", owner="user_a")
    await make_ci(client, cost="5000", status="planned")  # not committed: excluded
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    await pay(client, mine, "4000", **paid("2026-04-01"))
    await pay(client, mine, "1000", due_date=yesterday)
    p = (await client.get(f"{API}/analytics/pending-payouts?owner=user_a")).json()
    # 1000 scheduled + 5000 unplanned remainder.
    assert p == {"amount": "6000.00", "creators": 1, "oldest_due_date": yesterday, "overdue": 1}
    p = (await client.get(f"{API}/analytics/pending-payouts?owner=unassigned")).json()
    assert p["amount"] == "0.00"


async def test_csv_export(client):
    ci = await make_ci(client)
    inf = ci["influencer_id"]
    await client.patch(f"{API}/influencers/{inf}/tax", json={"pan": PAN})
    await client.patch(f"{API}/influencers/{inf}", json={"name": "=HYPERLINK(1)"})
    await pay(client, ci, "30000.10", **paid("2026-04-05", reference="+91", invoice_number="@x"))
    await pay(client, ci, "30000", **paid("2026-05-05", tds_amount="6000.01"))
    await pay(client, ci, "999", **paid("2026-03-31"))  # previous FY
    await pay(client, ci, "5")  # pending: not exported

    r = await client.get(f"{API}/export/payments.csv?fy=2026-27")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.content.startswith("﻿".encode())
    lines = r.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("FY,Creator,PAN last4,PAN status,GSTIN,Campaign,Invoice no.")
    assert len(lines) == 3
    first, second = lines[1].split(","), lines[2].split(",")
    assert first[:5] == ["FY 2026-27", "'=HYPERLINK(1)", "234F", "provided", ""]
    assert (first[6], first[9], first[10], first[12]) == ("'@x", "'+91", "30000.10", "0.00")
    # Second crosses 50k: catch-up suggestion on 60000.10 -> 6000.
    assert (second[10], second[12], second[13], second[14]) == (
        "30000.00",
        "6000.00",
        "6000.01",
        "23999.99",
    )
    assert "verify with your CA" in lines[1]
    assert PAN not in r.text


def test_migration_down_up_keeps_data():
    """upgrade head -> downgrade this revision -> upgrade head, with rows present."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from alembic import command
    from tests.conftest import ROOT, TEST_DATABASE_URL

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    prev = ScriptDirectory.from_config(cfg).get_revision("e7a1c9d40b52").down_revision

    import asyncpg
    from sqlalchemy.engine import make_url

    url = make_url(TEST_DATABASE_URL)

    async def sql(q):
        conn = await asyncpg.connect(
            user=url.username,
            password=url.password,
            host=url.host,
            port=url.port,
            database=url.database,
        )
        try:
            return await conn.fetch(q)
        finally:
            await conn.close()

    asyncio.run(
        sql(
            "INSERT INTO influencers (id, org_id, name, created_at, updated_at) "
            "VALUES (gen_random_uuid(), 'org_mig', 'Mig', now(), now())"
        )
    )
    command.downgrade(cfg, prev)
    command.upgrade(cfg, "head")
    rows = asyncio.run(sql("SELECT pan_status FROM influencers WHERE org_id = 'org_mig'"))
    assert [r["pan_status"] for r in rows] == ["missing"]
    asyncio.run(sql("DELETE FROM influencers WHERE org_id = 'org_mig'"))
