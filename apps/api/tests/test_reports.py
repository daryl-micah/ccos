from app.api.routes import reports
from app.api.routes.reports import MAX_UPLOAD_BYTES

API = "/api/v1"


async def test_oversize_upload_413(client):
    big = b"name\n" + b"x" * MAX_UPLOAD_BYTES
    r = await client.post(f"{API}/import/influencers", files={"file": ("big.csv", big, "text/csv")})
    assert r.status_code == 413


async def test_bad_row_400_and_nothing_created(client, monkeypatch):
    # Excel numeric cells arrive as ints, which InfluencerCreate rejects for str fields.
    monkeypatch.setattr(
        reports,
        "parse_influencer_rows",
        lambda *_: [{"name": "Good"}, {"name": "Bad", "phone": 5551234}],
    )
    csv = b"name\nGood\n"
    r = await client.post(f"{API}/import/influencers", files={"file": ("x.csv", csv, "text/csv")})
    assert r.status_code == 400, r.text
    assert (await client.get(f"{API}/influencers")).json() == []
