from app.analysis import (
    agent_metrics,
    analyze,
    backward_trace,
    compare,
    confirmed_keys_from,
    reexecuted_keys_from,
    rollback_preview,
)
from app.models import EdgeKind, ErrorEvidence, EventStatus as S
from tests.fixtures import DEMO_SUSPECT, DEMO_TAINTED, T, Builder, demo_counterfactual, demo_events


def seq_of(events, eid):
    return next(e.seq for e in events if e.id == eid)


def test_demo_root_cause():
    a = analyze(demo_events())
    assert a.detections == ["review"]
    assert [r.event_id for r in a.root_causes] == ["fx_resp"]
    root = a.root_causes[0]
    assert root.agent_id == "researcher"
    assert not root.confirmed
    assert root.confidence >= 0.8
    assert any("0.92" in s for s in root.evidence)
    assert a.events["fx_resp"].status == S.ROOT_CANDIDATE


def test_demo_statuses():
    a = analyze(demo_events())
    st = {k: v.status for k, v in a.events.items()}
    for eid in DEMO_TAINTED - {"fx_resp"}:
        assert st[eid] == S.PROPAGATED, eid
    for eid in DEMO_SUSPECT:
        assert st[eid] == S.SUSPECT, eid
    # Revenue and competitor paths are clean.
    assert st["rev_resp"] == S.VALIDATED
    assert st["news_resp"] == S.VALIDATED
    assert st["plan_resp"] == S.VALIDATED
    for eid in ["rev_call", "news_call", "news_msg", "wr_recv_news", "fx_call", "plan_ckpt"]:
        assert st[eid] == S.UNKNOWN, eid
    assert all(not v.invalidated for v in a.events.values())
    assert any("esperado 129.6" in s for s in a.events["review"].evidence)


def test_demo_edges():
    a = analyze(demo_events())
    e = a.edges
    assert e["fx_resp->mem_write"] == EdgeKind.CONFIRMED
    assert e["mem_write->mem_read"] == EdgeKind.CONFIRMED  # cross-agent
    assert e["wr_msg->rv_recv"] == EdgeKind.CONFIRMED
    assert e["wr_recv->wr_outline_call"] == EdgeKind.POTENTIAL
    assert e["wr_outline_call->wr_outline"] == EdgeKind.POTENTIAL
    assert e["rev_resp->mem_write"] == EdgeKind.CAUSAL
    assert e["news_resp->news_msg"] == EdgeKind.CAUSAL
    assert e["fx_call->fx_resp"] == EdgeKind.CAUSAL


def test_upto_seq_hides_future_and_detection():
    evs = demo_events()
    cut = seq_of(evs, "an_resp")
    a = analyze(evs, upto_seq=cut)
    assert a.upto_seq == cut
    assert a.detections == [] and a.root_causes == []
    for e in evs:
        if e.seq > cut:
            assert a.events[e.id].status == S.PENDING
        else:
            assert a.events[e.id].status in (S.VALIDATED, S.UNKNOWN)
    # Detection is visible exactly when its seq is reached.
    a2 = analyze(evs, upto_seq=seq_of(evs, "review"))
    assert a2.detections == ["review"]


def test_confirmed_and_invalidated():
    main = demo_events()
    cf = demo_counterfactual(main)
    branches = {"cf1": cf}
    a = analyze(main, confirmed_keys=confirmed_keys_from(branches), reexecuted_keys=reexecuted_keys_from(branches))
    assert a.events["fx_resp"].status == S.ROOT_CONFIRMED
    assert a.root_causes[0].confirmed and a.root_causes[0].confidence == 1.0
    assert a.events["wr_draft"].invalidated
    assert not a.events["news_resp"].invalidated
    # The counterfactual branch itself is clean, with the intervened event marked.
    acf = analyze(cf)
    assert acf.events["cf1:fx_resp"].status == S.INTERVENED
    assert acf.root_causes == []
    assert acf.events["cf1:review"].status == S.VALIDATED


def test_backward_trace_crosses_agents_to_root():
    evs = demo_events()
    t = backward_trace(evs, "review")
    assert t.steps[0].event_ids == ["review"] and t.steps[0].depth == 0
    reached = [eid for s in t.steps for eid in s.event_ids]
    assert "fx_resp" in reached
    agents = {e.agent_id for e in evs if e.id in reached}
    assert {"reviewer", "writer", "analyst", "researcher", "planner"} <= agents
    assert "rv_recv->review" in t.steps[1].edges
    assert [r.event_id for r in t.root_causes] == ["fx_resp"]
    # Each event appears once, at its shortest distance.
    assert len(reached) == len(set(reached))
    # Trace from a clean branch doesn't report the root.
    assert backward_trace(evs, "news_msg").root_causes == []


def test_rollback_preview_invalidates_only_descendants():
    evs = demo_events()
    p = rollback_preview(evs, "fx_resp")
    assert set(p.invalidated) == DEMO_TAINTED | DEMO_SUSPECT
    assert "rev_resp" in p.preserved and "news_msg" in p.preserved and "fx_call" in p.preserved
    assert p.checkpoint_id == "res_ckpt0"
    assert p.affected_agents == ["researcher", "analyst", "writer", "reviewer"]
    assert p.reexecutions == 14 and p.full_restart_events == len(evs)
    assert p.estimated_savings_pct == round(100 * (1 - 14 / len(evs)), 1)
    assert p.estimated_tokens_saved == 200  # planner llm call + response


def test_compare():
    main = demo_events()
    c = compare(main, demo_counterfactual(main))
    assert c.original == "main" and c.counterfactual == "cf1"
    assert "researcher:rev_resp" in c.reused and "writer:wr_recv_news" in c.reused
    assert "researcher:fx_resp" in c.changed and "writer:wr_draft" in c.changed
    assert "writer:wr_outline" in c.reexecuted and "writer:wr_outline" not in c.changed
    assert len(c.reexecuted) == 14
    assert not set(c.reused) & set(c.reexecuted)
    assert c.only_original == [] and c.only_counterfactual == []
    assert c.final_original["report"] == "ACME facturó 110.4 M USD"
    assert c.final_counterfactual["report"] == "ACME facturó 129.6 M USD"


def test_agent_metrics():
    main = demo_events()
    m = {x.agent_id: x for x in agent_metrics(main, {"cf1": demo_counterfactual(main)})}
    assert list(m) == ["planner", "researcher", "analyst", "writer", "reviewer"]
    r = m["researcher"]
    assert (r.originated, r.corrected, r.propagated, r.received) == (1, 1, 1, 0)
    assert r.recovery_cost_events == 14
    assert r.recovery_cost_tokens == 720
    assert r.causal_impact == round(14 / len(main), 3)
    assert (m["analyst"].received, m["analyst"].propagated) == (1, 1)
    assert (m["writer"].received, m["writer"].propagated) == (1, 1)
    assert (m["reviewer"].received, m["reviewer"].detected) == (1, 1)
    assert m["planner"] == type(m["planner"])(agent_id="planner")


def test_no_errors():
    evs = demo_events(rate=1.08, inject_error=False)
    a = analyze(evs)
    assert a.detections == [] and a.root_causes == []
    for e in evs:
        expected = S.VALIDATED if e.eval and e.eval.passed else S.UNKNOWN
        assert a.events[e.id].status == expected
    assert set(a.edges.values()) == {EdgeKind.CAUSAL}
    m = agent_metrics(evs, {})
    assert all(x.originated == 0 and x.causal_impact == 0 for x in m)


def two_candidates():
    b = Builder()
    b.add("a_call", "a", T.TOOL_CALL, input={"q": "x"}, tool="src.a")
    b.add("a_resp", "a", T.TOOL_RESPONSE, ["a_call"], output=7, tool="src.a")
    b.add("b_call", "b", T.TOOL_CALL, input={"q": "y"}, tool="src.b")
    b.add("b_resp", "b", T.TOOL_RESPONSE, ["b_call"], output=3, tool="src.b")
    b.add("sum", "c", T.LLM_RESPONSE, ["a_resp", "b_resp"], output=10)
    err = ErrorEvidence(kind="wrong_value", message="suma incorrecta", observed=10, taint_values=[7, 3])
    b.add("check", "c", T.EVALUATION, ["sum"], passed=False, error=err)
    return b.events


def test_two_candidates_share_confidence():
    single = analyze(demo_events()).root_causes[0].confidence
    a = analyze(two_candidates())
    roots = {r.event_id: r for r in a.root_causes}
    assert set(roots) == {"a_resp", "b_resp"}
    assert roots["a_resp"].confidence == roots["b_resp"].confidence < single
    assert any("2 candidatos" in s for s in roots["a_resp"].evidence)
    assert a.events["sum"].status == S.PROPAGATED
    assert a.edges["a_resp->sum"] == EdgeKind.CONFIRMED


def test_numeric_match_respects_boundaries():
    b = Builder()
    b.add("x", "a", T.TOOL_RESPONSE, output=10.92)
    b.add("y", "a", T.LLM_RESPONSE, ["x"], output="valor 0.925")
    b.add("chk", "a", T.EVALUATION, ["y"], passed=False, error=ErrorEvidence(kind="k", message="m", observed=0.92))
    a = analyze(b.events)
    # Nothing upstream carries exactly 0.92: the detection itself is the only candidate.
    assert [r.event_id for r in a.root_causes] == ["chk"]
    assert a.events["x"].status == S.UNKNOWN
