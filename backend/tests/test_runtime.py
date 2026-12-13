import asyncio
import json

from app.models import EventType
from app.runtime import Runtime, descendants
from app.scenarios import demo


def run_demo(branch="main", **kw):
    params = {k: kw.pop(k) for k in ["inject_error"] if k in kw}
    rt = Runtime("r", branch, **kw)
    final = asyncio.run(demo.run(rt, **params))
    return rt, final


def by_key(events):
    return {e.key: e for e in events}


def test_deterministic():
    a, fa = run_demo()
    b, fb = run_demo()
    assert fa == fb
    assert [(e.key, e.type, e.parents, e.output, e.tokens) for e in a.events] == \
           [(e.key, e.type, e.parents, e.output, e.tokens) for e in b.events]
    assert 30 <= len(a.events) <= 50
    assert [e.seq for e in a.events] == list(range(len(a.events)))
    assert len({e.key for e in a.events}) == len(a.events)
    assert set(e.agent_id for e in a.events) == set(demo.AGENTS)


def test_injected_error_detected():
    rt, final = run_demo()
    errors = [e for e in rt.events if e.error]
    assert len(errors) == 1
    err = errors[0]
    assert err.agent_id == "reviewer" and err.type == EventType.EVALUATION and err.eval.passed is False
    assert err.error.observed == 110.4 and err.error.expected == 129.6 and err.error.taint_values == [0.92]
    assert by_key(rt.events)["researcher:fx"].output["rate"] == 0.92
    assert final["review"] == "fail"


def test_clean_run_passes():
    rt, final = run_demo(inject_error=False)
    assert not any(e.error for e in rt.events)
    assert final["review"] == "pass"
    assert final["report"]["revenue_usd"] == 129.6
    assert demo.known_good("researcher:fx")["rate"] == 1.08


def test_bad_values_first_appear_in_fx_response():
    """The taint analysis relies on 0.92 appearing only downstream of the fx tool response."""
    rt, _ = run_demo()
    fx = by_key(rt.events)["researcher:fx"]
    down = descendants(rt.events, fx.id)
    for e in rt.events:
        if "0.92" in json.dumps(e.output) or "110.4" in json.dumps(e.output):
            assert e.id == fx.id or e.id in down, e.key


def test_metadata():
    rt, _ = run_demo()
    ev = by_key(rt.events)
    assert ev["analyst:convert"].tokens.input > 0 and ev["analyst:convert"].tokens.output > 0
    assert all(e.latency_ms is not None for e in rt.events)
    # checkpoint_id points to the agent's latest earlier checkpoint
    assert ev["researcher:fx"].checkpoint_id == ev["researcher:ckpt.assigned"].id
    assert ev["analyst:msg.result.sent"].checkpoint_id == ev["analyst:ckpt"].id
    assert ev["reviewer:review"].session_id != ev["writer:draft"].session_id
    # memory_read depends on the writer of the value (cross-agent)
    assert ev["researcher:mem.fx_rate"].id in ev["analyst:read.fx_rate"].parents


def test_counterfactual_replay():
    orig, _ = run_demo()
    snapshot = [e.model_copy(deep=True) for e in orig.events]
    fx = by_key(orig.events)["researcher:fx"]
    corrected = {"pair": "EUR/USD", "rate": 1.08, "source": "fx.rate"}

    cf, final = run_demo("cf-1", original=orig.events, override={fx.key: corrected}, note="fix rate")

    # original untouched
    assert [e.model_dump() for e in orig.events] == [e.model_dump() for e in snapshot]

    down_keys = {e.key for e in orig.events if e.id in descendants(orig.events, fx.id)}
    cfk = by_key(cf.events)
    assert set(cfk) == set(by_key(orig.events))
    ok = by_key(orig.events)
    for key, e in cfk.items():
        assert e.branch_id == "cf-1" and e.id != ok[key].id
        if key == fx.key:
            assert e.reused_from is None
            assert e.intervention.kind == "correct_output"
            assert e.intervention.before["rate"] == 0.92 and e.intervention.after == corrected
        elif key in down_keys:
            assert e.reused_from is None and e.intervention is None, key
        else:
            assert e.reused_from == ok[key].id, key
            assert e.output == ok[key].output and e.tokens.input == 0 and e.latency_ms == 0
    # independent paths were reused, downstream re-executed
    assert cfk["researcher:competitor_note"].reused_from
    assert cfk["reviewer:ref_rate"].reused_from
    assert cfk["researcher:revenue"].reused_from
    assert cfk["analyst:convert"].reused_from is None
    assert cfk["analyst:convert"].output["revenue_usd"] == 129.6
    review = cfk["reviewer:review"]
    assert review.eval.passed and review.error is None
    assert final["review"] == "pass"
    # parents are ids in the new branch
    ids = {e.id for e in cf.events}
    assert all(p in ids for e in cf.events for p in e.parents)


def test_override_scalar_and_input():
    orig, _ = run_demo()
    cf, final = run_demo("cf-1", original=orig.events, override={"researcher:fx": 1.08})
    assert final["review"] == "pass"
    # correcting an input event (tool_call args) re-executes the tool with the new args
    cf2, _ = run_demo("cf-2", original=orig.events,
                      override={"researcher:fx.call": {"base": "EUR", "quote": "GBP"}})
    ev = by_key(cf2.events)
    assert ev["researcher:fx.call"].intervention.kind == "correct_input"
    assert ev["researcher:fx"].output["pair"] == "EUR/GBP" and ev["researcher:fx"].reused_from is None


def test_step_delay_only_for_executed_events():
    import time
    orig, _ = run_demo()
    t = time.perf_counter()
    cf, _ = run_demo("cf-1", original=orig.events, override={"researcher:fx": 1.08}, step_delay_ms=20)
    elapsed = time.perf_counter() - t
    executed = sum(1 for e in cf.events if e.reused_from is None)
    assert executed < len(cf.events)
    assert elapsed < 0.02 * len(cf.events)


def test_every_event_has_summary_main_and_counterfactual():
    orig, _ = run_demo()
    assert all(e.summary.strip() for e in orig.events)
    ev = by_key(orig.events)
    assert ev["researcher:fx"].summary == "La herramienta fx.rate devuelve 0.92 USD por EUR"
    assert "120 M EUR × 0.92 = 110.4 M USD" in ev["analyst:convert"].summary
    assert "esperaba 129.6, encontró 110.4 → falla" in ev["reviewer:review"].summary
    # narration before the detection never judges the value
    for e in orig.events[: ev["reviewer:review"].seq]:
        assert not any(w in e.summary.lower() for w in ("incorrect", "erróne", "error", "mal ")), e.summary

    cf, _ = run_demo("cf-1", original=orig.events, override={"researcher:fx": 1.08}, note="tasa del BCE")
    assert all(e.summary.strip() for e in cf.events)
    cfk = by_key(cf.events)
    for e in cf.events:
        if e.reused_from:
            assert e.summary == ev[e.key].summary
    assert "0.92 → 1.08" in cfk["researcher:fx"].summary and "tasa del BCE" in cfk["researcher:fx"].summary
    assert "129.6 M USD" in cfk["analyst:convert"].summary
    assert "aprueba" in cfk["reviewer:review"].summary


def test_default_summaries():
    async def scenario(rt):
        a = await rt.tool("researcher", "t", "fx.rate", {"base": "EUR", "quote": "USD"}, lambda args: 1.0, [])
        b = await rt.send("analyst", "writer", "m", {"x": 1}, [a.id])
        await rt.llm("writer", "l", "hola", [b.id], mock=lambda: "ok")
        await rt.memory_write("writer", "w", "k", 3, [])
        await rt.memory_read("writer", "r", "k", [])
        await rt.checkpoint("writer", "c", {}, [])
        await rt.tool("writer", "bad", "x", {}, lambda args: 1, [], summary=lambda out: out["missing"])

    rt = Runtime("r")
    asyncio.run(scenario(rt))
    s = {e.key: e.summary for e in rt.events}
    assert all(s.values())
    assert s["t.call"].startswith("Researcher llama a la herramienta fx.rate")
    assert s["m.sent"].startswith("Analyst le envía un mensaje a Writer")
    assert s["m.received"] == "Writer recibe el mensaje de Analyst"
    assert s["bad"].startswith("La herramienta x le responde a Writer")  # broken summary falls back


def test_scenario_narration():
    assert demo.TITLE and demo.DESCRIPTION
    assert set(demo.AGENT_ROLES) == set(demo.AGENTS) and all(demo.AGENT_ROLES.values())
    assert "0.92" in demo.injected_fault(True) and demo.injected_fault(False) is None
