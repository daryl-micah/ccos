from app.core import clerk

API = "/api/v1"


async def test_non_member_owner_rejected(client, monkeypatch):
    async def not_member(org_id, user_id):
        return False

    monkeypatch.setattr(clerk, "is_org_member", not_member)
    r = await client.post(f"{API}/campaigns", json={"name": "c", "owner_user_id": "user_x"})
    assert r.status_code == 422


async def test_member_and_self_owner_allowed(client, monkeypatch):
    async def member(org_id, user_id):
        return True

    monkeypatch.setattr(clerk, "is_org_member", member)
    assert (
        await client.post(f"{API}/campaigns", json={"name": "c", "owner_user_id": "user_x"})
    ).status_code == 201
    # default owner = caller, no Clerk call needed
    assert (await client.post(f"{API}/campaigns", json={"name": "d"})).status_code == 201
