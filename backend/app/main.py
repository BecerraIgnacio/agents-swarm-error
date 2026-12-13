"""FastAPI app. Owned by the `runtime` worker. See docs/CONTRACT.md for the API."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app import analysis
from app.models import (
    AgentMetrics,
    Analysis,
    BranchInfo,
    Comparison,
    Event,
    RollbackPreview,
    RollbackRequest,
    RunInfo,
    RunSnapshot,
    Trace,
)
from app.runtime import Runtime
from app.scenarios import SCENARIOS
from app.store import RunState, Store

log = logging.getLogger(__name__)

app = FastAPI(title="Swarm Debugger")
store = Store()
_tasks: set[asyncio.Task] = set()  # keep references so background runs are not garbage-collected
# Scenario params and delay of each run, so counterfactual branches replay with the same ones.
_params: dict[str, dict[str, Any]] = {}
_delays: dict[str, int] = {}

KEEPALIVE_S = 15.0


class DemoStart(BaseModel):
    inject_error: bool = True
    step_delay_ms: int = 400


# ---- helpers -------------------------------------------------------------------


def _run(run_id: str) -> RunState:
    state = store.get(run_id)
    if state is None:
        raise HTTPException(404, f"run {run_id} not found")
    return state


def _branch_events(state: RunState, branch_id: str) -> list[Event]:
    if state.branch(branch_id) is None:
        raise HTTPException(404, f"branch {branch_id} not found")
    return state.branch_events(branch_id)


def _event(events: list[Event], event_id: str) -> Event:
    ev = next((e for e in events if e.id == event_id), None)
    if ev is None:
        raise HTTPException(404, f"event {event_id} not found in branch")
    return ev


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _scenario_context(scenario, params: dict[str, Any]) -> dict[str, Any]:
    """Narration fields for RunInfo. Every one is optional in a scenario module, so new scenarios can define their own."""
    fault = getattr(scenario, "injected_fault", None)
    return {
        "title": getattr(scenario, "TITLE", "") or getattr(scenario, "TASK", ""),
        "description": getattr(scenario, "DESCRIPTION", ""),
        "agent_roles": dict(getattr(scenario, "AGENT_ROLES", {})),
        "injected_fault": fault(**params) if callable(fault) else fault,
    }


async def _execute(state: RunState, rt: Runtime, params: dict[str, Any]) -> None:
    scenario = SCENARIOS[state.info.scenario]
    try:
        final = await scenario.run(rt, **params)
    except Exception:
        log.exception("scenario failed run=%s branch=%s", rt.run_id, rt.branch_id)
        store.finish_branch(rt.run_id, rt.branch_id, "failed")
    else:
        store.finish_branch(rt.run_id, rt.branch_id, "done", final)


# ---- endpoints -----------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.post("/api/demo/start")
async def demo_start(body: DemoStart | None = None) -> RunInfo:
    body = body or DemoStart()
    scenario = SCENARIOS["demo"]
    params = {"inject_error": body.inject_error}
    state = store.create_run(scenario.NAME, scenario.AGENTS, **_scenario_context(scenario, params))
    run_id = state.info.run_id
    _params[run_id] = params
    _delays[run_id] = max(0, body.step_delay_ms)
    rt = Runtime(run_id, "main", emit=store.add_event, step_delay_ms=_delays[run_id])
    _spawn(_execute(state, rt, _params[run_id]))
    return state.info


@app.get("/api/runs")
def list_runs() -> list[RunInfo]:
    return [s.info for s in store.runs.values()]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> RunSnapshot:
    state = _run(run_id)
    return RunSnapshot(run=state.info, events=state.events)


@app.get("/api/runs/{run_id}/analysis")
def get_analysis(run_id: str, branch: str = "main", upto_seq: int | None = None) -> Analysis:
    state = _run(run_id)
    _branch_events(state, branch)
    return store.analyze(state, branch, upto_seq)


@app.get("/api/runs/{run_id}/trace")
def get_trace(run_id: str, from_event: str, branch: str = "main") -> Trace:
    events = _branch_events(_run(run_id), branch)
    _event(events, from_event)
    return analysis.backward_trace(events, from_event)


@app.get("/api/runs/{run_id}/rollback/preview")
def get_rollback_preview(run_id: str, event_id: str, branch: str = "main") -> RollbackPreview:
    events = _branch_events(_run(run_id), branch)
    _event(events, event_id)
    return analysis.rollback_preview(events, event_id)


@app.post("/api/runs/{run_id}/rollback")
async def rollback(run_id: str, req: RollbackRequest, branch: str = "main") -> BranchInfo:
    state = _run(run_id)
    parent = state.branch(branch)
    if parent is None:
        raise HTTPException(404, f"branch {branch} not found")
    if parent.status == "running":
        raise HTTPException(409, f"branch {branch} is still running")
    events = state.branch_events(branch)
    target = _event(events, req.event_id)

    corrected = req.corrected_output
    if corrected is None:
        corrected = SCENARIOS[state.info.scenario].known_good(target.key)
    if corrected is None:
        raise HTTPException(400, f"no known-good value for {target.key}; send corrected_output")
    if corrected == target.output:
        raise HTTPException(400, "corrected_output is identical to the original output; nothing to replay")

    new_branch = store.add_branch(run_id, branch, target.id, target.key)
    rt = Runtime(run_id, new_branch.branch_id, emit=store.add_event, step_delay_ms=_delays.get(run_id, 0),
                 original=events, override={target.key: corrected}, note=req.note)
    _spawn(_execute(state, rt, _params.get(run_id, {})))
    return new_branch


@app.get("/api/runs/{run_id}/compare")
def get_compare(run_id: str, counterfactual: str, original: str = "main") -> Comparison:
    state = _run(run_id)
    c = analysis.compare(_branch_events(state, original), _branch_events(state, counterfactual))
    # The scenario's return value is the real final result; the event-based guess is only a fallback while running.
    finals = {b.branch_id: b.final_output for b in state.info.branches}
    c.final_original = finals.get(original) or c.final_original
    c.final_counterfactual = finals.get(counterfactual) or c.final_counterfactual
    return c


@app.get("/api/runs/{run_id}/metrics")
def get_metrics(run_id: str) -> list[AgentMetrics]:
    state = _run(run_id)
    branches = {b.branch_id: state.branch_events(b.branch_id) for b in state.info.branches if b.branch_id != "main"}
    return analysis.agent_metrics(state.branch_events("main"), branches)


@app.get("/api/runs/{run_id}/stream")
async def stream(run_id: str, request: Request, follow: bool = True) -> StreamingResponse:
    """follow=false (extra, not in the contract) closes after the history replay; handy for curl and tests."""
    _run(run_id)
    history, queue = store.subscribe(run_id)

    async def gen():
        try:
            for name, data in history:
                yield f"event: {name}\ndata: {data}\n\n"
            while follow and not await request.is_disconnected():
                try:
                    name, data = await asyncio.wait_for(queue.get(), KEEPALIVE_S)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {name}\ndata: {data}\n\n"
        finally:
            store.unsubscribe(run_id, queue)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
