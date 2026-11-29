import pytest

from app.api.routes import instagram as ig_routes
from tests.conftest import ORG_B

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
