"""Helpers to build event graphs by hand for analysis tests."""

from __future__ import annotations

from typing import Any

from app.models import ErrorEvidence, EvalResult, Event, EventType, Intervention, Tokens, ToolInfo

T = EventType


class Builder:
    """Appends events with auto seq. Ids are short names; `key` = "agent:name"."""

    def __init__(self, run_id: str = "run1", branch_id: str = "main"):
        self.run_id = run_id
        self.branch_id = branch_id
        self.events: list[Event] = []

    def add(
        self,
        id: str,
        agent: str,
        type: EventType,
        parents: list[str] = (),
        output: Any = None,
        input: Any = None,
        passed: bool | None = None,
        error: ErrorEvidence | None = None,
        tool: str | None = None,
        tokens: int = 0,
        **kw,
    ) -> str:
        seq = len(self.events)
        self.events.append(
            Event(
                id=id,
                run_id=self.run_id,
                branch_id=self.branch_id,
                key=f"{agent}:{id}",
                seq=seq,
                ts=float(seq),
                agent_id=agent,
                session_id=f"s-{agent}",
                type=type,
                parents=list(parents),
                input=input,
                output=output,
                tool=ToolInfo(name=tool) if tool else None,
                eval=EvalResult(passed=passed) if passed is not None else None,
                error=error,
                tokens=Tokens(input=tokens, output=tokens) if tokens else None,
                **kw,
            )
        )
        return id


REVIEW_ERROR = ErrorEvidence(
    kind="wrong_value",
    message="revenue_usd no coincide con el recálculo",
    field="revenue_usd",
    expected=129.6,
    observed=110.4,
    taint_values=[0.92],
)


def demo_events(rate: float = 0.92, inject_error: bool = True) -> list[Event]:
    """Hand-built graph shaped like the demo scenario in docs/CONTRACT.md."""
    usd = round(120 * rate, 1)
    b = Builder()
    b.add("plan_call", "planner", T.LLM_CALL, input="Market report: EU revenue of ACME in USD", tokens=50)
    b.add("plan_resp", "planner", T.LLM_RESPONSE, ["plan_call"], output={"subtasks": ["revenue_eur", "fx", "competitor"]}, passed=True, tokens=50)
    b.add("plan_msg", "planner", T.MESSAGE_SENT, ["plan_resp"], output={"to": "researcher", "subtasks": 3})
    b.add("plan_ckpt", "planner", T.CHECKPOINT)
    b.add("res_recv", "researcher", T.MESSAGE_RECEIVED, ["plan_msg"], output={"from": "planner", "subtasks": 3})
    b.add("res_ckpt0", "researcher", T.CHECKPOINT)
    b.add("rev_call", "researcher", T.TOOL_CALL, ["res_recv"], input={"company": "ACME"}, tool="finance_db.revenue")
    b.add("rev_resp", "researcher", T.TOOL_RESPONSE, ["rev_call"], output=120, passed=True, tool="finance_db.revenue")
    b.add("fx_call", "researcher", T.TOOL_CALL, ["res_recv"], input={"pair": "EURUSD"}, tool="fx.rate")
    b.add("fx_resp", "researcher", T.TOOL_RESPONSE, ["fx_call"], output=rate, tool="fx.rate")
    b.add("news_call", "researcher", T.TOOL_CALL, ["res_recv"], input={"q": "ACME competitors"}, tool="news.search")
    b.add("news_resp", "researcher", T.TOOL_RESPONSE, ["news_call"], output="BETA creció 5% en la UE", passed=True, tool="news.search")
    b.add("mem_write", "researcher", T.MEMORY_WRITE, ["rev_resp", "fx_resp"], output={"revenue_eur": 120, "fx": rate})
    b.add("news_msg", "researcher", T.MESSAGE_SENT, ["news_resp"], output={"to": "writer", "note": "BETA creció 5% en la UE"})
    b.add("res_ckpt", "researcher", T.CHECKPOINT)
    b.add("mem_read", "analyst", T.MEMORY_READ, ["mem_write"], output={"revenue_eur": 120, "fx": rate})
    b.add("an_call", "analyst", T.LLM_CALL, ["mem_read"], input=f"Calcular 120 * {rate}", tokens=40)
    b.add("an_resp", "analyst", T.LLM_RESPONSE, ["an_call"], output={"revenue_usd": usd}, tokens=40)
    b.add("an_msg", "analyst", T.MESSAGE_SENT, ["an_resp"], output={"to": "writer", "revenue_usd": usd})
    b.add("an_ckpt", "analyst", T.CHECKPOINT)
    b.add("wr_recv", "writer", T.MESSAGE_RECEIVED, ["an_msg"], output={"from": "analyst", "revenue_usd": usd})
    b.add("wr_recv_news", "writer", T.MESSAGE_RECEIVED, ["news_msg"], output={"from": "researcher", "note": "BETA creció 5% en la UE"})
    # Outline depends on the tainted message but does not carry the value -> suspect.
    b.add("wr_outline_call", "writer", T.LLM_CALL, ["wr_recv", "wr_recv_news"], input="Armar estructura del reporte", tokens=60)
    b.add("wr_outline", "writer", T.LLM_RESPONSE, ["wr_outline_call"], output="Intro / Ingresos / Competencia", tokens=60)
    b.add("wr_draft_call", "writer", T.LLM_CALL, ["wr_outline", "wr_recv"], input=f"Redactar con revenue_usd={usd}", tokens=80)
    b.add("wr_draft", "writer", T.LLM_RESPONSE, ["wr_draft_call"], output=f"ACME facturó {usd} M USD en la UE. BETA creció 5%.", tokens=80)
    b.add("wr_msg", "writer", T.MESSAGE_SENT, ["wr_draft"], output={"to": "reviewer", "report": f"ACME facturó {usd} M USD"})
    b.add("wr_ckpt", "writer", T.CHECKPOINT)
    b.add("rv_recv", "reviewer", T.MESSAGE_RECEIVED, ["wr_msg"], output={"from": "writer", "report": f"ACME facturó {usd} M USD"})
    if inject_error:
        b.add("review", "reviewer", T.EVALUATION, ["rv_recv"], output={"recomputed": 129.6}, passed=False, error=REVIEW_ERROR)
    else:
        b.add("review", "reviewer", T.EVALUATION, ["rv_recv"], output={"recomputed": usd}, passed=True)
    return b.events


DEMO_TAINTED = {
    "fx_resp", "mem_write", "mem_read", "an_call", "an_resp", "an_msg",
    "wr_recv", "wr_draft_call", "wr_draft", "wr_msg", "rv_recv", "review",
}  # fmt: skip
DEMO_SUSPECT = {"wr_outline_call", "wr_outline"}


def demo_counterfactual(main: list[Event], branch_id: str = "cf1") -> list[Event]:
    """Replay of the demo with fx_resp corrected to 1.08: downstream re-executed, rest copied."""
    fixed = {e.id: e for e in demo_events(rate=1.08, inject_error=False)}
    redo = {"fx_resp"} | {
        "mem_write", "mem_read", "an_call", "an_resp", "an_msg", "wr_recv", "wr_outline_call",
        "wr_outline", "wr_draft_call", "wr_draft", "wr_msg", "rv_recv", "review",
    }  # fmt: skip
    out = []
    for e in main:
        src = fixed[e.id] if e.id in redo else e
        upd: dict[str, Any] = {
            "id": f"{branch_id}:{e.id}",
            "branch_id": branch_id,
            "parents": [f"{branch_id}:{p}" for p in e.parents],
            "reused_from": None if e.id in redo else e.id,
        }
        if e.id not in redo:
            upd["tokens"] = None  # copied: zero cost
        if e.id == "fx_resp":
            upd["intervention"] = Intervention(kind="correct_output", before=0.92, after=1.08, note="tasa corregida")
        out.append(src.model_copy(update=upd))
    return out
