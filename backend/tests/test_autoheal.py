import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import healing
from app.main import app
from app.runtime import Runtime
from app.scenarios import demo
from app.store import Store

EXPECTED_ROOT = {"fx": "researcher:fx", "revenue": "researcher:revenue", "calc": "analyst:convert"}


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


def branch_events(snap, branch):
    return [e for e in snap["events"] if e["branch_id"] == branch]


def start(client, **body):
    r = client.post("/api/demo/start", json={"step_delay_ms": 0, "autoheal": True, **body})
    assert r.status_code == 200, r.text
    return r.json()["run_id"]


@pytest.mark.parametrize("fault", ["fx", "revenue", "calc"])
def test_autoheal_cures_each_fault(client, fault, monkeypatch):
    monkeypatch.setattr(demo, "known_good", lambda key: (_ for _ in ()).throw(AssertionError("known_good used")))

    run_id = start(client, fault=fault)
    snap = wait_done(client, run_id)
    run = snap["run"]
    assert run["autoheal"] is True and run["llm"] == "mock" and run["injected_fault"]
    # no POST /rollback anywhere: the only counterfactual is the one autoheal created
    assert [b["branch_id"] for b in run["branches"]] == ["main", run["heal"][0]["branch_id"]]

    main_events = branch_events(snap, "main")
    detection = next(e for e in main_events if e["error"])
    assert detection["key"] == "reviewer:review"
    root = next(e for e in main_events if e["key"] == EXPECTED_ROOT[fault])

    heal = run["heal"]
    assert len(heal) == 1, heal
    attempt = heal[0]
    assert attempt["status"] == "healed" and attempt["source"] == "evidence" and attempt["explanation"]
    assert attempt["root_event"] == root["id"] and attempt["detection_event"] == detection["id"]
    assert run["active_branch"] == attempt["branch_id"] != "main"

    healed = branch_events(snap, run["active_branch"])
    branch = next(b for b in run["branches"] if b["branch_id"] == run["active_branch"])
    assert branch["status"] == "done" and branch["final_output"]["review"] == "pass"
    review = next(e for e in healed if e["key"] == "reviewer:review")
    assert review["eval"]["passed"] and review["error"] is None
    intervened = next(e for e in healed if e["intervention"])
    assert intervened["key"] == root["key"] and intervened["output"] == attempt["corrected_output"]

    a = client.get(f"/api/runs/{run_id}/analysis?branch=main").json()
    assert a["root_causes"][0]["event_id"] == root["id"] and a["root_causes"][0]["confirmed"] is True

    # main is untouched and still records the failure
    assert next(b for b in run["branches"] if b["branch_id"] == "main")["final_output"]["review"] == "fail"
    assert all(e["intervention"] is None and e["reused_from"] is None for e in main_events)


def test_autoheal_off_and_clean_runs(client):
    snap = wait_done(client, start(client, autoheal=False))
    assert snap["run"]["heal"] == [] and snap["run"]["active_branch"] == "main" and len(snap["run"]["branches"]) == 1
    snap = wait_done(client, start(client, inject_error=False))
    assert snap["run"]["heal"] == [] and snap["run"]["injected_fault"] is None


def test_heal_published_over_sse(client):
    run_id = start(client, fault="revenue")
    wait_done(client, run_id)
    # history replay only carries the latest RunInfo; it must reflect the healed state
    text = client.get(f"/api/runs/{run_id}/stream?follow=false").text
    runs = [json.loads(b.split("data: ", 1)[1]) for b in text.split("\n\n") if b.startswith("event: run")]
    assert runs[-1]["heal"][0]["status"] == "healed" and runs[-1]["active_branch"] != "main"


def test_claude_llm_unavailable_is_400(client, monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "app.llm_claude":
            raise ImportError("missing")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    r = client.post("/api/demo/start", json={"llm": "claude", "step_delay_ms": 0})
    assert r.status_code == 400 and "claude" in r.json()["detail"]


def _main_branch(fault):
    store = Store()
    state = store.create_run("demo", demo.AGENTS, autoheal=True)
    state.params = {"inject_error": True, "fault": fault}
    return store, state


def test_evidence_corrector_never_uses_known_good(monkeypatch):
    def boom(key):
        raise AssertionError("known_good must not be used")

    monkeypatch.setattr(demo, "known_good", boom)
    monkeypatch.setattr(demo, "_clean_outputs", boom)

    async def go():
        for fault in ["fx", "revenue", "calc"]:
            store, state = _main_branch(fault)
            state.healing = True
            rt = Runtime(state.info.run_id, emit=store.add_event)
            await healing.run_and_heal(store, state, rt, healing.EvidenceCorrector(demo))
            assert state.info.heal[-1].status == "healed", fault
    asyncio.run(go())


def test_uncurable_fault_ends_after_three_failed_attempts():
    class BadCorrector:
        source = "llm"

        def __init__(self):
            self.calls = 0

        async def correct(self, root, detection, events):
            self.calls += 1
            return {**root.output, "rate": 0.5 + self.calls / 100}, "valor equivocado"

    async def go():
        store, state = _main_branch("fx")
        state.healing = True
        rt = Runtime(state.info.run_id, emit=store.add_event)
        corrector = BadCorrector()
        await asyncio.wait_for(healing.run_and_heal(store, state, rt, corrector), 10)
        return state, corrector

    state, corrector = asyncio.run(go())
    assert corrector.calls == 3
    assert [a.status for a in state.info.heal] == ["failed"] * 3
    assert [a.attempt for a in state.info.heal] == [1, 2, 3]
    assert state.info.active_branch == "main" and state.info.status == "done"
    assert all(b.status == "done" for b in state.info.branches)


def test_repeated_or_missing_correction_does_not_replay():
    class Stubborn:
        async def correct(self, root, detection, events):
            return {**root.output, "rate": 0.5}, "siempre lo mismo"

    class Silent:
        async def correct(self, root, detection, events):
            return None

    class Broken:
        async def correct(self, root, detection, events):
            raise RuntimeError("cli caído")

    async def go(corrector):
        store, state = _main_branch("fx")
        state.healing = True
        await healing.run_and_heal(store, state, Runtime(state.info.run_id, emit=store.add_event), corrector)
        return state

    st = asyncio.run(go(Stubborn()))
    assert [a.status for a in st.info.heal] == ["failed"] * 3
    assert len(st.info.branches) == 2  # main + one replay; the repeats were rejected without running
    for c in (Silent(), Broken()):
        st = asyncio.run(go(c))
        assert [a.status for a in st.info.heal] == ["failed"] * 3 and len(st.info.branches) == 1
        assert st.info.status == "done"
    assert "cli caído" in st.info.heal[0].explanation


def test_injected_fault_descriptions_and_clean_params():
    assert "fx.rate" in demo.injected_fault(True, "fx")
    assert "finance_db" in demo.injected_fault(True, "revenue")
    assert "LLM" in demo.injected_fault(True, "calc")
    assert demo.injected_fault(True, None) is None and demo.injected_fault(False, "calc") is None


@pytest.mark.parametrize("fault", ["revenue", "calc"])
def test_summaries_do_not_judge_before_detection(fault):
    rt = Runtime("r")
    asyncio.run(demo.run(rt, fault=fault))
    review = next(e for e in rt.events if e.key == "reviewer:review")
    for e in rt.events[: review.seq]:
        assert not any(w in e.summary.lower() for w in ("incorrect", "erróne", "error", "mal ", "equivoc")), e.summary
