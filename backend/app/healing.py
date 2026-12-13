"""Autonomous healing: detect -> identify source -> correct -> continue, with no human in the loop.

Also owns branch execution and forking, shared by `POST /rollback` (human) and `autoheal` (autonomous), so both
create counterfactual branches exactly the same way.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

from app.models import Event, EventType, HealAttempt
from app.runtime import Runtime
from app.scenarios import SCENARIOS
from app.store import RunState, Store

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
_tasks: set[asyncio.Task] = set()  # keep references so background runs are not garbage-collected


def spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def execute(store: Store, state: RunState, rt: Runtime) -> None:
    """Run the scenario on rt's branch and mark the branch done/failed. Never raises."""
    scenario = SCENARIOS[state.info.scenario]
    try:
        final = await scenario.run(rt, **state.params)
    except Exception:
        log.exception("scenario failed run=%s branch=%s", rt.run_id, rt.branch_id)
        store.finish_branch(rt.run_id, rt.branch_id, "failed")
    else:
        store.finish_branch(rt.run_id, rt.branch_id, "done", final)


def fork(store: Store, state: RunState, branch: str, target: Event, corrected: Any, note: str = ""):
    """Counterfactual branch of `branch` with `target`'s output replaced by `corrected`; runs in background.
    Returns (BranchInfo, task)."""
    run_id = state.info.run_id
    new = store.add_branch(run_id, branch, target.id, target.key)
    rt = Runtime(run_id, new.branch_id, llm=state.llm, emit=store.add_event, step_delay_ms=state.step_delay_ms,
                 original=state.branch_events(branch), override={target.key: corrected}, note=note)
    return new, spawn(execute(store, state, rt))


class Corrector(Protocol):
    async def correct(self, root: Event, detection: Event, events: list[Event]) -> tuple[Any, str] | None:
        """Corrected output for `root` and a Spanish one-line explanation; None if it cannot propose one."""


class EvidenceCorrector:
    """Mock-mode corrector: the scenario derives the fix from evidence the evaluator gathered (never known_good)."""

    source = "evidence"

    def __init__(self, scenario) -> None:
        self.scenario = scenario

    async def correct(self, root: Event, detection: Event, events: list[Event]) -> tuple[Any, str] | None:
        return self.scenario.correct(root, detection, events)


def _branch_passed(state: RunState, branch_id: str) -> bool:
    if state.branch(branch_id).status != "done":
        return False
    evals = [e for e in state.branch_events(branch_id) if e.type == EventType.EVALUATION and e.eval]
    return bool(evals) and evals[-1].eval.passed


async def autoheal(store: Store, state: RunState, corrector: Corrector, branch: str = "main",
                   max_attempts: int = MAX_ATTEMPTS) -> bool:
    """Heal a finished branch with a detection. Root candidates are tried by confidence, cycling back when exhausted
    (a non-deterministic corrector may propose something else), up to `max_attempts`. Returns True if healed."""
    try:
        events = state.branch_events(branch)
        analysis = store.analyze(state, branch)
        roots = [r.event_id for r in analysis.root_causes]
        if not analysis.detections or not roots:
            return False
        by_id = {e.id: e for e in events}
        detection = by_id[analysis.detections[0]]
        tried: dict[str, list[Any]] = {}  # root id -> corrections that already failed

        for n in range(1, max_attempts + 1):
            root = by_id[roots[(n - 1) % len(roots)]]
            attempt = HealAttempt(attempt=n, detection_event=detection.id, root_event=root.id,
                                  source=getattr(corrector, "source", "llm"))
            state.info.heal.append(attempt)
            store.publish_run(state)

            try:
                proposal = await corrector.correct(root, detection, events)
            except Exception as exc:
                log.exception("corrector failed run=%s root=%s", state.info.run_id, root.id)
                proposal, attempt.explanation = None, f"El corrector falló: {exc}"
            if proposal is not None:
                attempt.corrected_output, attempt.explanation = proposal
            reason = None
            if proposal is None:
                reason = attempt.explanation or "El corrector no pudo proponer una corrección"
            elif attempt.corrected_output == root.output:
                reason = "La corrección propuesta es idéntica a la salida original"
            elif attempt.corrected_output in tried.get(root.id, []):
                reason = "La corrección propuesta ya se probó y falló"
            if reason:
                attempt.status, attempt.explanation = "failed", reason
                store.publish_run(state)
                continue

            new, task = fork(store, state, branch, root, attempt.corrected_output,
                             note=f"autoheal #{n}: {attempt.explanation}")
            attempt.branch_id = new.branch_id
            store.publish_run(state)
            await task

            if _branch_passed(state, new.branch_id):
                attempt.status = "healed"
                state.info.active_branch = new.branch_id
                store.publish_run(state)
                return True
            attempt.status = "failed"
            tried.setdefault(root.id, []).append(attempt.corrected_output)
            store.publish_run(state)
        return False
    finally:
        store.set_healing(state, False)


async def run_and_heal(store: Store, state: RunState, rt: Runtime, corrector: Corrector | None) -> None:
    """Execute the main branch; with a corrector (autoheal on), heal it if it ends with a detection."""
    await execute(store, state, rt)
    if corrector is not None:
        await autoheal(store, state, corrector, rt.branch_id)
