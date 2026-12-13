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

TITLE = "Informe de mercado: ingresos de ACME en la UE, en dólares"
DESCRIPTION = (
    "Un equipo de cinco agentes prepara un informe breve con los ingresos de ACME en la Unión Europea expresados en USD. "
    "El Planner reparte el trabajo, el Researcher consigue los ingresos en euros y el tipo de cambio, el Analyst hace la "
    "conversión, el Writer redacta el informe y el Reviewer lo controla recalculando el número por su cuenta."
)
AGENT_ROLES = {
    "planner": "Coordinador: divide la tarea en subtareas y las asigna",
    "researcher": "Investigador: consulta herramientas (ingresos, tipo de cambio, noticias) y deja los datos en memoria",
    "analyst": "Analista: convierte los ingresos de EUR a USD",
    "writer": "Redactor: escribe el informe con el análisis y la nota sobre la competencia",
    "reviewer": "Revisor: recalcula el resultado con una tasa de referencia y aprueba o rechaza el informe",
}


def injected_fault(inject_error: bool = True) -> str | None:
    """Plain description of the fault this run carries, for the UI (None on a clean run)."""
    if not inject_error:
        return None
    return f"La herramienta fx.rate devuelve {INJECTED_RATE} en lugar de {CORRECT_RATE} (tipo de cambio EUR→USD)"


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


def _fmt(x: Any) -> str:
    return str(int(x)) if isinstance(x, float) and x.is_integer() else str(x)


async def run(rt: Runtime, inject_error: bool = True) -> dict[str, Any]:
    # Summaries narrate each step with the values actually used. They never judge a value: only the reviewer's
    # evaluation says something is wrong. Summaries that depend on an event's own output are lambdas over it.

    # ---- planner: split the task -------------------------------------------------------------------------
    plan = await rt.llm("planner", "planner:plan", f"Split the task into subtasks: {TASK}", [], mock=lambda: {
        "subtasks": [
            {"id": "a", "task": "EU revenue of ACME in EUR", "owner": "researcher"},
            {"id": "b", "task": "EUR->USD exchange rate", "owner": "researcher"},
            {"id": "c", "task": "competitor note", "owner": "researcher"},
        ]},
        call_summary="Planner le pide al LLM que divida la tarea «informe de ingresos de ACME en la UE, en USD»",
        summary="El LLM propone 3 subtareas: (a) ingresos de ACME en EUR, (b) tipo de cambio EUR→USD, "
                "(c) nota sobre la competencia")
    mem_plan = await rt.memory_write("planner", "planner:mem.plan", "plan", plan.output, [plan.id],
                                     summary="Planner guarda el plan en la memoria compartida")
    ck = await rt.checkpoint("planner", "planner:ckpt", {"step": "plan", "subtasks": 3}, [mem_plan.id],
                             summary="Planner guarda un checkpoint: plan listo")
    r_fin = await rt.send("planner", "researcher", "planner:msg.financials",
                          {"subtasks": ["a", "b"], "company": "ACME", "region": "EU"}, [ck.id],
                          summary="Planner le encarga a Researcher los datos financieros: ingresos en EUR y tipo de cambio",
                          received_summary="Researcher recibe el encargo de los datos financieros")
    r_comp = await rt.send("planner", "researcher", "planner:msg.competitor",
                           {"subtasks": ["c"], "competitor": "Globex"}, [ck.id],
                           summary="Planner le encarga a Researcher una nota sobre el competidor Globex",
                           received_summary="Researcher recibe el encargo de la nota sobre Globex")
    r_crit = await rt.send("planner", "reviewer", "planner:msg.criteria",
                           {"check": "revenue_usd", "tolerance": 0.01}, [ck.id],
                           summary="Planner le pide a Reviewer que controle revenue_usd con tolerancia 0.01",
                           received_summary="Reviewer recibe el criterio de control: revenue_usd, tolerancia 0.01")

    # ---- researcher: financials, interleaved with the reviewer preparing its reference --------------
    ck = await rt.checkpoint("researcher", "researcher:ckpt.assigned", {"step": "assigned", "subtasks": ["a", "b", "c"]},
                             [r_fin.id, r_comp.id], summary="Researcher guarda un checkpoint: tiene asignadas 3 subtareas")
    rev = await rt.tool("researcher", "researcher:revenue", "finance_db.revenue",
                        {"company": "ACME", "region": "EU", "year": 2025}, _revenue_db, [ck.id],
                        call_summary="Researcher consulta finance_db.revenue (ACME, UE, 2025)",
                        summary=lambda out: f"finance_db.revenue devuelve ingresos de {_fmt(_num(out, 'revenue'))} M EUR")
    mem_rev = await rt.memory_write("researcher", "researcher:mem.revenue_eur", "revenue_eur",
                                    _num(rev.output, "revenue"), [rev.id],
                                    summary=lambda v: f"Researcher guarda revenue_eur = {_fmt(v)} M EUR en la memoria compartida")
    ref = await rt.tool("reviewer", "reviewer:ref_rate", "ecb.reference_rate",
                        {"base": "EUR", "quote": "USD"}, _reference_rate, [r_crit.id],
                        call_summary="Reviewer consulta la tasa de referencia del BCE (EUR→USD) para tener contra qué comparar",
                        summary=lambda out: f"ecb.reference_rate devuelve {_num(out, 'rate')} USD por EUR")
    fx = await rt.tool("researcher", "researcher:fx", "fx.rate", {"base": "EUR", "quote": "USD"},
                       _fx_rate(inject_error), [ck.id],
                       call_summary="Researcher llama a la herramienta fx.rate (EUR→USD)",
                       summary=lambda out: f"La herramienta fx.rate devuelve {_num(out, 'rate')} USD por EUR")
    mem_fx = await rt.memory_write("researcher", "researcher:mem.fx_rate", "fx_eur_usd", _num(fx.output, "rate"), [fx.id],
                                   summary=lambda v: f"Researcher guarda fx_eur_usd = {_fmt(v)} en la memoria compartida")
    ck = await rt.checkpoint("researcher", "researcher:ckpt.financials",
                             {"step": "financials", "memory": ["revenue_eur", "fx_eur_usd"]}, [mem_rev.id, mem_fx.id],
                             summary="Researcher guarda un checkpoint: datos financieros listos")
    a_data = await rt.send("researcher", "analyst", "researcher:msg.data_ready",
                           {"ready": ["revenue_eur", "fx_eur_usd"]}, [ck.id],
                           summary="Researcher le avisa a Analyst que revenue_eur y fx_eur_usd ya están en memoria",
                           received_summary="Analyst recibe el aviso de que los datos están listos")

    # ---- researcher: competitor note (independent of the financial path) ----
    news = await rt.tool("researcher", "researcher:news", "news.search",
                         {"query": r_comp.output["competitor"] + " EU"}, _news, [r_comp.id],
                         call_summary=f"Researcher busca noticias sobre {r_comp.output['competitor']} en la UE (news.search)",
                         summary=lambda out: f"news.search devuelve {len(out['headlines'])} titulares sobre Globex")
    note = await rt.llm("researcher", "researcher:competitor_note",
                        "Summarize competitor news in one sentence.", [news.id],
                        context=news.output["headlines"],
                        mock=lambda: {"competitor": "Globex", "note": "Globex is growing in the EU (+4% YoY sales)."},
                        call_summary="Researcher le pide al LLM que resuma las noticias de Globex en una frase",
                        summary="El LLM resume: Globex crece en la UE (+4% de ventas interanual)")
    ck = await rt.checkpoint("researcher", "researcher:ckpt.competitor", {"step": "competitor"}, [note.id],
                             summary="Researcher guarda un checkpoint: nota de competencia lista")
    w_note = await rt.send("researcher", "writer", "researcher:msg.competitor_note", note.output, [ck.id],
                           summary="Researcher le envía a Writer la nota sobre Globex",
                           received_summary="Writer recibe la nota sobre Globex")

    # ---- analyst: convert EUR -> USD ---------------------------------------------------------------------
    rd_rev = await rt.memory_read("analyst", "analyst:read.revenue_eur", "revenue_eur", [a_data.id],
                                  summary=lambda v: f"Analyst lee revenue_eur = {_fmt(v)} M EUR de la memoria")
    rd_fx = await rt.memory_read("analyst", "analyst:read.fx_rate", "fx_eur_usd", [a_data.id],
                                 summary=lambda v: f"Analyst lee fx_eur_usd = {_fmt(v)} de la memoria")
    eur, rate = _num(rd_rev.output, "revenue"), _num(rd_fx.output, "rate")
    conv = await rt.llm("analyst", "analyst:convert",
                        f"Convert {eur} M EUR to USD using rate {rate} EUR/USD.", [rd_rev.id, rd_fx.id],
                        mock=lambda: {"revenue_eur": eur, "rate": rate, "revenue_usd": round(eur * rate, 2)},
                        call_summary=f"Analyst le pide al LLM convertir {_fmt(eur)} M EUR a USD con la tasa {_fmt(rate)}",
                        summary=lambda out: f"Analyst calcula {_fmt(out['revenue_eur'])} M EUR × {_fmt(out['rate'])} "
                                            f"= {_fmt(out['revenue_usd'])} M USD")
    selfcheck = await rt.evaluate(
        "analyst", "analyst:selfcheck", [conv.id], input=conv.output,
        check=lambda: (
            {"consistent": abs(conv.output["revenue_usd"] - eur * rate) < 0.01, "revenue_usd": conv.output["revenue_usd"]},
            EvalResult(passed=abs(conv.output["revenue_usd"] - eur * rate) < 0.01, score=1.0,
                       detail="arithmetic is consistent with the inputs"),
            None,
        ),
        summary=lambda out: (f"Analyst verifica su cuenta: {_fmt(out['revenue_usd'])} es consistente con los datos que leyó"
                             if out["consistent"] else
                             f"Analyst verifica su cuenta: {_fmt(out['revenue_usd'])} no cierra con los datos que leyó"))
    ck = await rt.checkpoint("analyst", "analyst:ckpt", {"step": "convert", "result_ready": True}, [selfcheck.id],
                             summary="Analyst guarda un checkpoint: conversión lista")
    w_res = await rt.send("analyst", "writer", "analyst:msg.result", conv.output, [selfcheck.id, ck.id],
                          summary=f"Analyst le envía el resultado a Writer: {_fmt(conv.output['revenue_usd'])} M USD",
                          received_summary=f"Writer recibe el resultado de Analyst: {_fmt(conv.output['revenue_usd'])} M USD")

    # ---- writer: draft and render the report -------------------------------------------------------------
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
                         mock=lambda: {"title": TASK, "sections": sections, "revenue_usd": res["revenue_usd"]},
                         call_summary="Writer le pide al LLM redactar el informe con el análisis y la nota de Globex",
                         summary=lambda out: f"El LLM redacta un informe de {len(out['sections'])} secciones: "
                                             f"ingresos de ACME en la UE = {_fmt(out['revenue_usd'])} M USD")
    render = await rt.tool("writer", "writer:render", "doc.render", {"sections": draft.output["sections"]},
                           _render, [draft.id],
                           call_summary="Writer manda el borrador a doc.render para generar el documento",
                           summary=lambda out: f"doc.render genera el documento {out['doc_id']} ({out['word_count']} palabras)")
    ck = await rt.checkpoint("writer", "writer:ckpt", {"step": "draft", "doc_id": render.output["doc_id"]}, [render.id],
                             summary="Writer guarda un checkpoint: informe redactado")
    v_draft = await rt.send("writer", "reviewer", "writer:msg.draft", draft.output, [draft.id, ck.id],
                            summary="Writer le envía el informe a Reviewer para su control",
                            received_summary=f"Reviewer recibe el informe (revenue_usd = "
                                             f"{_fmt(draft.output['revenue_usd'])} M USD)")

    # ---- reviewer: recompute independently -----------------------------------
    rv_rev = await rt.memory_read("reviewer", "reviewer:read.revenue_eur", "revenue_eur", [v_draft.id],
                                  summary=lambda v: f"Reviewer lee revenue_eur = {_fmt(v)} M EUR de la memoria para recalcular")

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
        return out, EvalResult(passed=False, score=0.0, detail="revenue_usd no coincide con la referencia"), ErrorEvidence(
            kind="wrong_value", field="revenue_usd", expected=expected, observed=observed, taint_values=[implied_rate],
            message=f"el informe dice {observed} M USD, pero {rev_eur} M EUR × tasa de referencia {ref_rate} = {expected} M USD; "
                    f"la tasa usada ({implied_rate}) parece incorrecta")

    def review_summary(out: dict[str, Any]) -> str:
        if out["verdict"] == "pass":
            return (f"Reviewer recalcula con la tasa de referencia: esperaba {_fmt(out['expected_usd'])}, "
                    f"encontró {_fmt(out['reported_usd'])} → aprueba")
        return (f"Reviewer recalcula: esperaba {_fmt(out['expected_usd'])}, encontró {_fmt(out['reported_usd'])} → falla "
                f"(la tasa implícita {_fmt(out['implied_rate'])} no coincide con la de referencia)")

    review = await rt.evaluate("reviewer", "reviewer:review", [v_draft.id, rv_rev.id, ref.id],
                               check=check, input={"draft": v_draft.output}, summary=review_summary)
    await rt.checkpoint("reviewer", "reviewer:ckpt", {"step": "review", "verdict": review.output["verdict"]}, [review.id],
                        summary=f"Reviewer guarda un checkpoint: informe "
                                f"{'aprobado' if review.output['verdict'] == 'pass' else 'rechazado'}")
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
