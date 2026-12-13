"""In-memory run store with asyncio pub/sub for SSE.

Everything runs on the server's event loop (single thread), so mutations and publishes need no locks; subscribe()
takes the history snapshot and registers the queue in the same synchronous step, so no message is lost or duplicated.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

from app import analysis
from app.models import Analysis, BranchInfo, Event, EventType, RunInfo

Message = tuple[str, str]  # (sse event name, json data)


@dataclass
class RunState:
    info: RunInfo
    events: list[Event] = field(default_factory=list)
    overrides: dict[str, str] = field(default_factory=dict)  # counterfactual branch_id -> intervened key
    subscribers: set[asyncio.Queue[Message]] = field(default_factory=set)
    # How branches of this run execute, so counterfactuals replay with the same scenario params, delay and LLM.
    params: dict[str, Any] = field(default_factory=dict)
    step_delay_ms: int = 0
    llm: Any = None  # runtime.LLM; None -> MockLLM
    healing: bool = False  # autoheal loop pending/active: the run is not done even if no branch is running

    def branch(self, branch_id: str) -> BranchInfo | None:
        return next((b for b in self.info.branches if b.branch_id == branch_id), None)

    def branch_events(self, branch_id: str) -> list[Event]:
        return [e for e in self.events if e.branch_id == branch_id]

    def children(self, branch_id: str) -> list[BranchInfo]:
        return [b for b in self.info.branches if b.parent_branch == branch_id]


class Store:
    def __init__(self) -> None:
        self.runs: dict[str, RunState] = {}

    # ---- runs / branches -----------------------------------------------------

    def create_run(self, scenario: str, agents: list[str], **context: Any) -> RunState:
        """`context`: optional RunInfo narration fields (title, description, agent_roles, injected_fault)."""
        run_id = f"run-{uuid.uuid4().hex[:8]}"
        state = RunState(RunInfo(run_id=run_id, scenario=scenario, agents=agents,
                                 branches=[BranchInfo(branch_id="main")], **context))
        self.runs[run_id] = state
        return state

    def get(self, run_id: str) -> RunState | None:
        return self.runs.get(run_id)

    def add_branch(self, run_id: str, parent: str, forked_at_event: str, override_key: str) -> BranchInfo:
        state = self.runs[run_id]
        n = sum(1 for b in state.info.branches if b.branch_id != "main") + 1
        branch = BranchInfo(branch_id=f"cf-{n}", parent_branch=parent, forked_at_event=forked_at_event)
        state.info.branches.append(branch)
        state.overrides[branch.branch_id] = override_key
        self._publish(state, "branch", branch)
        self._sync_run_status(state)
        return branch

    def finish_branch(self, run_id: str, branch_id: str, status: str, final_output=None) -> None:
        state = self.runs[run_id]
        branch = state.branch(branch_id)
        branch.status = status
        branch.final_output = final_output
        self._publish(state, "branch", branch)
        self._sync_run_status(state)
        # A finished counterfactual can confirm a root cause in its parent.
        if branch.parent_branch:
            self._publish_analysis(state, branch.parent_branch)

    def _sync_run_status(self, state: RunState) -> None:
        running = state.healing or any(b.status == "running" for b in state.info.branches)
        status = "running" if running else "done"
        if status != state.info.status:
            state.info.status = status
            self._publish(state, "run", state.info)

    def set_healing(self, state: RunState, healing: bool) -> None:
        state.healing = healing
        self._sync_run_status(state)

    def publish_run(self, state: RunState) -> None:
        """Publish RunInfo after an in-place change (heal attempts, active_branch)."""
        self._publish(state, "run", state.info)

    # ---- events ----------------------------------------------------------------

    def add_event(self, event: Event) -> None:
        state = self.runs[event.run_id]
        state.events.append(event)
        self._publish(state, "event", event)
        self._publish_analysis(state, event.branch_id)
        # A re-executed event in a counterfactual invalidates its counterpart in the parent branch.
        parent = state.branch(event.branch_id).parent_branch
        if parent and event.reused_from is None:
            self._publish_analysis(state, parent)

    # ---- analysis inputs -------------------------------------------------------

    def confirmed_keys(self, state: RunState, branch_id: str) -> frozenset[str]:
        """Keys intervened in finished child branches whose final evaluation passed."""
        keys = set()
        for child in state.children(branch_id):
            if child.status != "done":
                continue
            evals = [e for e in state.branch_events(child.branch_id) if e.type == EventType.EVALUATION and e.eval]
            if evals and evals[-1].eval.passed:
                keys.add(state.overrides[child.branch_id])
        return frozenset(keys)

    def reexecuted_keys(self, state: RunState, branch_id: str) -> frozenset[str]:
        children = {b.branch_id for b in state.children(branch_id)}
        return frozenset(e.key for e in state.events if e.branch_id in children and e.reused_from is None)

    def analyze(self, state: RunState, branch_id: str, upto_seq: int | None = None) -> Analysis:
        return analysis.analyze(state.branch_events(branch_id), upto_seq=upto_seq,
                                confirmed_keys=self.confirmed_keys(state, branch_id),
                                reexecuted_keys=self.reexecuted_keys(state, branch_id))

    def _publish_analysis(self, state: RunState, branch_id: str) -> None:
        if not state.subscribers:
            return  # nobody listening; subscribe() computes a fresh one anyway
        self._publish(state, "analysis", self.analyze(state, branch_id))

    # ---- pub/sub ---------------------------------------------------------------

    def _publish(self, state: RunState, name: str, model) -> None:
        msg = (name, model.model_dump_json())
        for q in state.subscribers:
            q.put_nowait(msg)

    def subscribe(self, run_id: str) -> tuple[list[Message], asyncio.Queue[Message]]:
        """History (run, branches, events, current analysis per branch) + a queue for live messages."""
        state = self.runs[run_id]
        history: list[Message] = [("run", state.info.model_dump_json())]
        history += [("branch", b.model_dump_json()) for b in state.info.branches]
        history += [("event", e.model_dump_json()) for e in state.events]
        for b in state.info.branches:
            history.append(("analysis", self.analyze(state, b.branch_id).model_dump_json()))
        q: asyncio.Queue[Message] = asyncio.Queue()
        state.subscribers.add(q)
        return history, q

    def unsubscribe(self, run_id: str, q: asyncio.Queue[Message]) -> None:
        state = self.runs.get(run_id)
        if state:
            state.subscribers.discard(q)
