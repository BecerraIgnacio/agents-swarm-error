import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import analysis
from app.main import app
from app.runtime import Runtime
from app.scenarios import demo
from app.store import Store




@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def wait_done(client, run_id, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = client.get(f"/api/runs/{run_id}").json()
        if snap["run"]["status"] == "done":
            return snap
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def start(client, **body):
    r = client.post("/api/demo/start", json={"step_delay_ms": 0, **body})
    assert r.status_code == 200
    return r.json()["run_id"]


def fx_event(snap, branch="main"):
    return next(e for e in snap["events"] if e["branch_id"] == branch and e["key"] == "researcher:fx")


def parse_sse(text):
    msgs = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if line and not line.startswith(":"))
        if "event" in lines:
            msgs.append((lines["event"], json.loads(lines["data"])))
    return msgs


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_demo_run_and_snapshot(client):
    run_id = start(client)
    snap = wait_done(client, run_id)
    assert snap["run"]["agents"] == demo.AGENTS
    main = [e for e in snap["events"] if e["branch_id"] == "main"]
    assert [e["seq"] for e in main] == list(range(len(main)))
    assert snap["run"]["branches"][0]["status"] == "done"
    assert snap["run"]["branches"][0]["final_output"]["review"] == "fail"
    errors = [e for e in main if e["error"]]
    assert errors[0]["error"]["observed"] == 110.4 and errors[0]["error"]["taint_values"] == [0.92]
    assert run_id in [r["run_id"] for r in client.get("/api/runs").json()]
    run = snap["run"]
    assert run["title"] and run["description"]
    assert set(run["agent_roles"]) == set(run["agents"]) and all(run["agent_roles"].values())
    assert "fx.rate" in run["injected_fault"]
    assert all(e["summary"] for e in main)


def test_clean_demo(client):
    snap = wait_done(client, start(client, inject_error=False))
    assert not any(e["error"] for e in snap["events"])
    assert snap["run"]["injected_fault"] is None and snap["run"]["title"]


def test_not_found(client):
    assert client.get("/api/runs/nope").status_code == 404
    run_id = start(client)
    wait_done(client, run_id)
    assert client.post(f"/api/runs/{run_id}/rollback", json={"event_id": "nope"}).status_code == 404
    assert client.post(f"/api/runs/{run_id}/rollback?branch=zzz", json={"event_id": "x"}).status_code == 404


def test_rollback_flow(client):
    run_id = start(client)
    snap = wait_done(client, run_id)
    fx = fx_event(snap)
    r = client.post(f"/api/runs/{run_id}/rollback?branch=main", json={"event_id": fx["id"], "note": "use ECB rate"})
    assert r.status_code == 200
    branch = r.json()
    assert branch["parent_branch"] == "main" and branch["forked_at_event"] == fx["id"]
    snap2 = wait_done(client, run_id)
    bid = branch["branch_id"]
    info = next(b for b in snap2["run"]["branches"] if b["branch_id"] == bid)
    assert info["status"] == "done" and info["final_output"]["review"] == "pass"
    cf = [e for e in snap2["events"] if e["branch_id"] == bid]
    cf_fx = fx_event(snap2, bid)
    assert cf_fx["intervention"]["after"]["rate"] == 1.08  # known-good value when corrected_output is omitted
    assert any(e["reused_from"] for e in cf) and any(not e["reused_from"] for e in cf)
    assert all(e["summary"] for e in cf)
    assert "0.92 → 1.08" in cf_fx["summary"]
    # original branch unchanged
    assert [e for e in snap2["events"] if e["branch_id"] == "main"] == [e for e in snap["events"] if e["branch_id"] == "main"]

    # explicit corrected value
    r = client.post(f"/api/runs/{run_id}/rollback", json={"event_id": fx["id"], "corrected_output": 1.08})
    snap3 = wait_done(client, run_id)
    assert next(b for b in snap3["run"]["branches"] if b["branch_id"] == r.json()["branch_id"])["final_output"]["review"] == "pass"


def test_sse_replays_history(client):
    run_id = start(client)
    snap = wait_done(client, run_id)
    r = client.get(f"/api/runs/{run_id}/stream?follow=false")
    assert r.headers["content-type"].startswith("text/event-stream")
    msgs = parse_sse(r.text)
    assert msgs[0][0] == "run" and msgs[0][1]["run_id"] == run_id
    assert [m[1]["id"] for m in msgs if m[0] == "event"] == [e["id"] for e in snap["events"]]
    assert any(m[0] == "branch" for m in msgs)
    assert any(m[0] == "analysis" for m in msgs)


def test_store_pubsub_live():
    """Late subscriber gets history then live messages, without gaps or duplicates."""
    store = Store()

    async def main():
        state = store.create_run("demo", demo.AGENTS)
        run_id = state.info.run_id
        rt = Runtime(run_id, emit=store.add_event, step_delay_ms=1)
        task = asyncio.create_task(demo.run(rt))
        await asyncio.sleep(0.02)  # let some events happen first
        history, q = store.subscribe(run_id)
        assert 0 < sum(n == "event" for n, _ in history) < 47  # full demo has 47 events
        final = await task
        store.finish_branch(run_id, "main", "done", final)
        live = []
        while not q.empty():
            live.append(q.get_nowait())
        return rt, history + live

    rt, msgs = asyncio.run(main())
    ids = [json.loads(d)["id"] for n, d in msgs if n == "event"]
    assert ids == [e.id for e in rt.events]
    assert ("run" in [n for n, _ in msgs[-2:]]) and json.loads(msgs[-1][1])["status"] == "done"


def test_analysis_endpoints(client):
    run_id = start(client)
    snap = wait_done(client, run_id)
    fx = fx_event(snap)
    review = next(e for e in snap["events"] if e["key"] == "reviewer:review")

    a = client.get(f"/api/runs/{run_id}/analysis?branch=main").json()
    assert review["id"] in a["detections"]
    assert a["root_causes"][0]["event_id"] == fx["id"]
    assert client.get(f"/api/runs/{run_id}/analysis?branch=main&upto_seq=5").json()["upto_seq"] == 5

    t = client.get(f"/api/runs/{run_id}/trace", params={"branch": "main", "from_event": review["id"]}).json()
    assert t["steps"][0]["event_ids"] == [review["id"]]

    p = client.get(f"/api/runs/{run_id}/rollback/preview", params={"branch": "main", "event_id": fx["id"]}).json()
    assert fx["id"] in p["invalidated"] and p["reexecutions"] < p["full_restart_events"]

    bid = client.post(f"/api/runs/{run_id}/rollback", json={"event_id": fx["id"]}).json()["branch_id"]
    wait_done(client, run_id)
    a = client.get(f"/api/runs/{run_id}/analysis?branch=main").json()
    assert a["root_causes"][0]["confirmed"] is True

    c = client.get(f"/api/runs/{run_id}/compare", params={"original": "main", "counterfactual": bid}).json()
    assert "researcher:fx" in c["changed"] and "researcher:revenue" in c["reused"]

    m = client.get(f"/api/runs/{run_id}/metrics").json()
    assert {x["agent_id"] for x in m} >= {"researcher"}



def test_rollback_rejects_noop_correction(client):
    run_id = start(client)
    snap = wait_done(client, run_id)
    fx = next(e for e in snap["events"] if e["key"] == "researcher:fx")
    r = client.post(f"/api/runs/{run_id}/rollback", json={"event_id": fx["id"], "corrected_output": fx["output"]})
    assert r.status_code == 400
