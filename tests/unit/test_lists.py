"""Stage 6: GET /posts, GET /campaigns?post_id=&limit=, jobs on CampaignOut."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.db import engine
from app.main import app

client = TestClient(app, raise_server_exceptions=False)


def post(title="t"):
    return client.post("/posts", json={"title": title, "body": "Big news. Come see."}).json()["id"]


def campaign(pid, platforms=("x",)):
    r = client.post("/campaigns", json={"post_id": pid, "platforms": list(platforms)})
    assert r.status_code == 201
    return r.json()


def test_posts_newest_first_with_limit():
    ids = [post(f"p{i}") for i in range(3)]
    r = client.get("/posts")
    assert r.status_code == 200
    assert [p["id"] for p in r.json()] == ids[::-1]
    assert set(r.json()[0]) == {"id", "title", "created_at"}
    assert [p["id"] for p in client.get("/posts?limit=2").json()] == ids[:0:-1]


@pytest.mark.parametrize("q", ["limit=0", "limit=101", "limit=abc", "limit=1.5"])
def test_posts_bad_limit_is_422(q):
    assert client.get(f"/posts?{q}").status_code == 422


def test_campaigns_filtered_newest_first_with_jobs():
    a, b = post(), post()
    c1, c2 = campaign(a, ("instagram", "x")), campaign(a)
    other = campaign(b)
    assert c1["jobs"] == []
    j1 = client.post(f"/campaigns/{c1['id']}/publish").json()

    r = client.get(f"/campaigns?post_id={a}")
    assert r.status_code == 200
    got = r.json()
    assert [c["id"] for c in got] == [c2["id"], c1["id"]]
    assert got[1]["jobs"] == [j1] and got[0]["jobs"] == []
    assert [e["status"] for e in got[1]["entries"]] == ["queued", "queued"]
    assert got[1] == client.get(f"/campaigns/{c1['id']}").json()

    all_ids = [c["id"] for c in client.get("/campaigns").json()]
    assert all_ids == [other["id"], c2["id"], c1["id"]]
    assert [c["id"] for c in client.get("/campaigns?limit=1").json()] == [other["id"]]
    assert client.get("/campaigns?post_id=999").json() == []


def test_campaign_jobs_newest_first(db):
    from app.models import Job

    cid = campaign(post())["id"]
    for status in ("done", "failed"):
        db.add(Job(kind="publish_campaign", payload={"campaign_id": cid}, status=status))
        db.commit()
    jobs = client.get(f"/campaigns/{cid}").json()["jobs"]
    assert [j["status"] for j in jobs] == ["failed", "done"]
    assert jobs[0]["id"] > jobs[1]["id"]


def test_campaign_list_is_not_n_plus_1():
    pid = post()
    for _ in range(5):
        campaign(pid, ("instagram", "x"))
    statements = []

    def count(*_):
        statements.append(1)

    event.listen(engine, "before_cursor_execute", count)
    try:
        assert len(client.get(f"/campaigns?post_id={pid}").json()) == 5
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(statements) <= 4  # campaigns, entries, jobs, llm costs


def test_campaign_cost_is_sum_of_llm_calls():
    from app.db import SessionLocal
    from app.models import LlmCall

    c = campaign(post(), ("instagram", "x"))
    assert c["cost_micro_usd"] == 0  # provider none: template rows cost 0
    with SessionLocal() as s:
        for e, cost in zip(c["entries"], (120, 30), strict=True):
            s.query(LlmCall).filter(LlmCall.entry_id == e["id"]).update({"cost_micro_usd": cost})
        s.commit()
    assert client.get(f"/campaigns/{c['id']}").json()["cost_micro_usd"] == 150
    assert client.get("/campaigns").json()[0]["cost_micro_usd"] == 150


@pytest.mark.parametrize(
    "q", ["post_id=0", "post_id=-1", "post_id=abc", f"post_id={2**63}", "limit=0", "limit=101"]
)
def test_campaigns_bad_query_is_422(q):
    assert client.get(f"/campaigns?{q}").status_code == 422
