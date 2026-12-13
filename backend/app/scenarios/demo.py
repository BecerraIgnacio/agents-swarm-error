"""Deterministic demo: "Market report: EU revenue of ACME in USD".

planner -> researcher (financials, competitor) -> analyst -> writer -> reviewer, with cross-agent dependencies through
messages and shared memory, and independent paths (competitor note, reviewer's reference rate) that a rollback on the
fx rate can reuse. Every LLM mock derives its answer from upstream event outputs, so overrides propagate naturally.
"""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from typing import Any

from app.models import ErrorEvidence, EvalResult
from app.runtime import Runtime

NAME = "demo"
AGENTS = ["planner", "researcher", "analyst", "writer", "reviewer"]
TASK = "Market report: EU revenue of ACME in USD"

CORRECT_RATE = 1.08
INJECTED_RATE = 0.92


def _revenue_db(args: dict[str, Any]) -> dict[str, Any]:
    return {"company": args["company"], "region": args["region"], "year": args["year"], "revenue": 120, "unit": "M EUR"}


def _fx_rate(inject_error: bool):
    def fn(args: dict[str, Any]) -> dict[str, Any]:
        rate = INJECTED_RATE if inject_error else CORRECT_RATE
        return {"pair": f"{args['base']}/{args['quote']}", "rate": rate, "source": "fx.rate"}
    return fn


def _reference_rate(args: dict[str, Any]) -> dict[str, Any]:
    return {"pair": f"{args['base']}/{args['quote']}", "rate": CORRECT_RATE, "source": "ecb.reference_rate"}


def _news(args: dict[str, Any]) -> dict[str, Any]:
    return {"query": args["query"], "headlines": [
        "Globex expands EU logistics network",
        "Globex Q3 EU sales up 4% year over year",
    ]}


def _render(args: dict[str, Any]) -> dict[str, Any]:
    return {"doc_id": "report-acme-eu", "format": "markdown", "sections": len(args["sections"]),
            "word_count": sum(len(s.split()) for s in args["sections"])}


def _num(value: Any, field: str) -> float:
    """Accept either the full tool payload or a bare number (a user-corrected value)."""
    return float(value[field] if isinstance(value, dict) else value)


async def run(rt: Runtime, inject_error: bool = True) -> dict[str, Any]:
    # ---- planner -------------------------------------------------------------
    plan = await rt.llm("planner", "planner:plan", f"Split the task into subtasks: {TASK}", [], mock=lambda: {
        "subtasks": [
            {"id": "a", "task": "EU revenue of ACME in EUR", "owner": "researcher"},
            {"id": "b", "task": "EUR->USD exchange rate", "owner": "researcher"},
            {"id": "c", "task": "competitor note", "owner": "researcher"},
        ]})
    mem_plan = await rt.memory_write("planner", "planner:mem.plan", "plan", plan.output, [plan.id])
    ck = await rt.checkpoint("planner", "planner:ckpt", {"step": "plan", "subtasks": 3}, [mem_plan.id])
    r_fin = await rt.send("planner", "researcher", "planner:msg.financials",
                          {"subtasks": ["a", "b"], "company": "ACME", "region": "EU"}, [ck.id])
    r_comp = await rt.send("planner", "researcher", "planner:msg.competitor",
                           {"subtasks": ["c"], "competitor": "Globex"}, [ck.id])
    r_crit = await rt.send("planner", "reviewer", "planner:msg.criteria",
                           {"check": "revenue_usd", "tolerance": 0.01}, [ck.id])

    # ---- researcher: financials, interleaved with the reviewer preparing its reference --------------
    ck = await rt.checkpoint("researcher", "researcher:ckpt.assigned", {"step": "assigned", "subtasks": ["a", "b", "c"]},
                             [r_fin.id, r_comp.id])
    rev = await rt.tool("researcher", "researcher:revenue", "finance_db.revenue",
                        {"company": "ACME", "region": "EU", "year": 2025}, _revenue_db, [ck.id])
    mem_rev = await rt.memory_write("researcher", "researcher:mem.revenue_eur", "revenue_eur",
                                    _num(rev.output, "revenue"), [rev.id])
    ref = await rt.tool("reviewer", "reviewer:ref_rate", "ecb.reference_rate",
                        {"base": "EUR", "quote": "USD"}, _reference_rate, [r_crit.id])
    fx = await rt.tool("researcher", "researcher:fx", "fx.rate", {"base": "EUR", "quote": "USD"},
                       _fx_rate(inject_error), [ck.id])
    mem_fx = await rt.memory_write("researcher", "researcher:mem.fx_rate", "fx_eur_usd", _num(fx.output, "rate"), [fx.id])
    ck = await rt.checkpoint("researcher", "researcher:ckpt.financials",
                             {"step": "financials", "memory": ["revenue_eur", "fx_eur_usd"]}, [mem_rev.id, mem_fx.id])
    a_data = await rt.send("researcher", "analyst", "researcher:msg.data_ready",
                           {"ready": ["revenue_eur", "fx_eur_usd"]}, [ck.id])

    # ---- researcher: competitor note (independent of the financial path) ----
    news = await rt.tool("researcher", "researcher:news", "news.search",
                         {"query": r_comp.output["competitor"] + " EU"}, _news, [r_comp.id])
    note = await rt.llm("researcher", "researcher:competitor_note",
                        "Summarize competitor news in one sentence.", [news.id],
                        context=news.output["headlines"],
                        mock=lambda: {"competitor": "Globex", "note": "Globex is growing in the EU (+4% YoY sales)."})
    ck = await rt.checkpoint("researcher", "researcher:ckpt.competitor", {"step": "competitor"}, [note.id])
    w_note = await rt.send("researcher", "writer", "researcher:msg.competitor_note", note.output, [ck.id])

    # ---- analyst -------------------------------------------------------------
    rd_rev = await rt.memory_read("analyst", "analyst:read.revenue_eur", "revenue_eur", [a_data.id])
    rd_fx = await rt.memory_read("analyst", "analyst:read.fx_rate", "fx_eur_usd", [a_data.id])
    eur, rate = _num(rd_rev.output, "revenue"), _num(rd_fx.output, "rate")
    conv = await rt.llm("analyst", "analyst:convert",
                        f"Convert {eur} M EUR to USD using rate {rate} EUR/USD.", [rd_rev.id, rd_fx.id],
                        mock=lambda: {"revenue_eur": eur, "rate": rate, "revenue_usd": round(eur * rate, 2)})
    selfcheck = await rt.evaluate(
        "analyst", "analyst:selfcheck", [conv.id], input=conv.output,
        check=lambda: (
            {"consistent": abs(conv.output["revenue_usd"] - eur * rate) < 0.01, "revenue_usd": conv.output["revenue_usd"]},
            EvalResult(passed=abs(conv.output["revenue_usd"] - eur * rate) < 0.01, score=1.0,
                       detail="arithmetic is consistent with the inputs"),
            None,
        ))
    ck = await rt.checkpoint("analyst", "analyst:ckpt", {"step": "convert", "result_ready": True}, [selfcheck.id])
    w_res = await rt.send("analyst", "writer", "analyst:msg.result", conv.output, [selfcheck.id, ck.id])

    # ---- writer --------------------------------------------------------------
    res, comp = w_res.output, w_note.output
    sections = [
        f"ACME EU revenue reached ${res['revenue_usd']}M (EUR {res['revenue_eur']}M at {res['rate']} EUR/USD).",
        comp["note"],
        "Outlook: stable demand in the EU market.",
    ]
    # The data goes into the prompt itself: it is what the model actually sees.
    draft = await rt.llm("writer", "writer:draft",
                         f"Write a short market report. Analysis: {json.dumps(res)}. Competitor: {comp['note']}",
                         [w_res.id, w_note.id],
                         mock=lambda: {"title": TASK, "sections": sections, "revenue_usd": res["revenue_usd"]})
    render = await rt.tool("writer", "writer:render", "doc.render", {"sections": draft.output["sections"]},
                           _render, [draft.id])
    ck = await rt.checkpoint("writer", "writer:ckpt", {"step": "draft", "doc_id": render.output["doc_id"]}, [render.id])
    v_draft = await rt.send("writer", "reviewer", "writer:msg.draft", draft.output, [draft.id, ck.id])

    # ---- reviewer: recompute independently -----------------------------------
    rv_rev = await rt.memory_read("reviewer", "reviewer:read.revenue_eur", "revenue_eur", [v_draft.id])

    def check():
        ref_rate = _num(ref.output, "rate")
        rev_eur = _num(rv_rev.output, "revenue")
        expected = round(rev_eur * ref_rate, 2)
        observed = v_draft.output["revenue_usd"]
        passed = abs(expected - observed) <= r_crit.output["tolerance"]
        implied_rate = round(observed / rev_eur, 4)
        out = {"expected_usd": expected, "reported_usd": observed, "verdict": "pass" if passed else "fail"}
        if passed:
            return out, EvalResult(passed=True, score=1.0, detail="revenue_usd matches the reference"), None
        out["implied_rate"] = implied_rate
        return out, EvalResult(passed=False, score=0.0, detail="revenue_usd does not match the reference"), ErrorEvidence(
            kind="wrong_value", field="revenue_usd", expected=expected, observed=observed, taint_values=[implied_rate],
            message=f"revenue_usd={observed} but {rev_eur} M EUR x reference rate {ref_rate} = {expected}; "
                    f"implied rate {implied_rate} looks wrong")

    review = await rt.evaluate("reviewer", "reviewer:review", [v_draft.id, rv_rev.id, ref.id],
                               check=check, input={"draft": v_draft.output})
    await rt.checkpoint("reviewer", "reviewer:ckpt", {"step": "review", "verdict": review.output["verdict"]}, [review.id])
    return {"report": draft.output, "review": review.output["verdict"]}


@cache
def _clean_outputs() -> dict[str, Any]:
    rt = Runtime("known-good")
    # Own thread so it works whether or not the caller is already inside an event loop.
    with ThreadPoolExecutor(1) as pool:
        pool.submit(asyncio.run, run(rt, inject_error=False)).result()
    return {e.key: e.output for e in rt.events}


def known_good(key: str) -> Any:
    """Output the event with this key has in a correct execution (used when a rollback has no corrected_output)."""
    return _clean_outputs().get(key)
