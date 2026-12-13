"""Shared contract. Mirrored 1:1 by frontend/src/types.ts — change both together."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EventType(StrEnum):
    LLM_CALL = "llm_call"
    LLM_RESPONSE = "llm_response"
    TOOL_CALL = "tool_call"
    TOOL_RESPONSE = "tool_response"
    MESSAGE_SENT = "message_sent"
    MESSAGE_RECEIVED = "message_received"
    MEMORY_READ = "memory_read"
    MEMORY_WRITE = "memory_write"
    CHECKPOINT = "checkpoint"
    EVALUATION = "evaluation"


class ToolInfo(BaseModel):
    name: str
    args: dict[str, Any] = {}


class EvalResult(BaseModel):
    passed: bool
    score: float | None = None
    detail: str = ""


class Tokens(BaseModel):
    input: int = 0
    output: int = 0


class ErrorEvidence(BaseModel):
    """Set on the event where a failure was DETECTED (usually an evaluation)."""

    kind: str  # e.g. "wrong_value", "schema", "exception"
    message: str
    field: str | None = None
    expected: Any = None
    observed: Any = None  # the bad value; analysis taint-tracks it through outputs
    taint_values: list[Any] = []  # other values believed wrong (e.g. a suspicious operand), also tracked


class Intervention(BaseModel):
    kind: str  # "correct_output" | "correct_input"
    before: Any = None
    after: Any = None
    note: str = ""


class Event(BaseModel):
    id: str  # unique across all branches
    run_id: str
    branch_id: str  # "main" for the original execution
    key: str  # stable logical identity across branches, e.g. "researcher:fetch_rate"
    seq: int  # logical clock, monotonic within a branch (0..n-1)
    ts: float  # wall clock seconds
    agent_id: str
    session_id: str
    type: EventType
    parents: list[str] = []  # causal dependencies (event ids, may cross agents/sessions)
    input: Any = None
    output: Any = None
    prompt: str | None = None
    context: list[str] = []
    tool: ToolInfo | None = None
    checkpoint_id: str | None = None  # last checkpoint this event can be restored from
    eval: EvalResult | None = None
    tokens: Tokens | None = None
    latency_ms: float | None = None
    error: ErrorEvidence | None = None
    reused_from: str | None = None  # counterfactual: copied (not re-executed) from this original event id
    intervention: Intervention | None = None
    summary: str = ""  # one human-readable sentence (Spanish) of what happened, written by the scenario/agent


class EventStatus(StrEnum):
    PENDING = "pending"  # gris
    VALIDATED = "validated"  # verde
    UNKNOWN = "unknown"  # azul
    SUSPECT = "suspect"  # amarillo: potentially affected
    PROPAGATED = "propagated"  # naranja: confirmed carried the error
    ROOT_CANDIDATE = "root_candidate"  # rojo (candidate)
    ROOT_CONFIRMED = "root_confirmed"  # rojo (confirmed)
    INTERVENED = "intervened"  # violeta


class EdgeKind(StrEnum):
    CAUSAL = "causal"  # plain dependency
    POTENTIAL = "potential"  # possible contamination path
    CONFIRMED = "confirmed"  # error confirmed to flow along this edge


class EventAnalysis(BaseModel):
    status: EventStatus
    invalidated: bool = False  # dashed border: invalidated by a rollback
    confidence: float | None = None
    evidence: list[str] = []


class RootCause(BaseModel):
    event_id: str
    agent_id: str
    confidence: float
    confirmed: bool
    evidence: list[str] = []


class Analysis(BaseModel):
    run_id: str
    branch_id: str
    upto_seq: int | None = None  # analysis computed only from events with seq <= upto_seq
    events: dict[str, EventAnalysis] = {}  # event_id -> analysis
    edges: dict[str, EdgeKind] = {}  # "parentId->childId" -> kind
    detections: list[str] = []  # event ids where errors were detected
    root_causes: list[RootCause] = []  # sorted by confidence desc


class TraceStep(BaseModel):
    depth: int
    event_ids: list[str]  # frontier reached at this depth
    edges: list[str]  # "parentId->childId" edges walked to reach it


class Trace(BaseModel):
    run_id: str
    branch_id: str
    from_event: str
    steps: list[TraceStep]  # step 0 = [from_event], then progressively earlier
    root_causes: list[RootCause]


class RollbackPreview(BaseModel):
    run_id: str
    branch_id: str
    target_event: str  # event selected for recovery
    checkpoint_id: str | None  # checkpoint event id state is restored to
    invalidated: list[str]  # events that would be re-executed / discarded
    preserved: list[str]  # events that can be kept
    affected_agents: list[str]
    reexecutions: int
    full_restart_events: int
    estimated_savings_pct: float  # 0..100, vs re-running everything
    estimated_tokens_saved: int


class RollbackRequest(BaseModel):
    event_id: str
    corrected_output: Any = None  # if None, the runtime's known-good value is used (demo)
    note: str = ""


class BranchInfo(BaseModel):
    branch_id: str
    parent_branch: str | None = None
    forked_at_event: str | None = None
    status: str = "running"  # running | done | failed
    final_output: Any = None


class Comparison(BaseModel):
    run_id: str
    original: str
    counterfactual: str
    reused: list[str]  # keys identical and copied
    changed: list[str]  # keys re-executed with different output
    reexecuted: list[str]  # keys re-executed (changed or not)
    only_original: list[str]
    only_counterfactual: list[str]
    final_original: Any = None
    final_counterfactual: Any = None


class AgentMetrics(BaseModel):
    agent_id: str
    originated: int = 0
    received: int = 0
    propagated: int = 0
    detected: int = 0
    corrected: int = 0
    recovery_cost_events: int = 0
    recovery_cost_tokens: int = 0
    causal_impact: float = 0.0  # 0..1 share of contaminated events downstream of this agent's roots


class HealAttempt(BaseModel):
    """One autonomous correction attempt: detect -> pick root -> correct -> replay -> check."""

    attempt: int  # 1-based
    detection_event: str  # event where the failure was detected
    root_event: str  # root-cause candidate being corrected
    corrected_output: Any = None
    source: str = ""  # who proposed the correction: "evidence" (scenario/evaluator data) | "llm"
    explanation: str = ""  # Spanish, one or two sentences: why this correction
    branch_id: str | None = None  # counterfactual branch running the correction
    status: str = "running"  # running | healed | failed


class RunInfo(BaseModel):
    run_id: str
    scenario: str
    status: str = "running"  # running | done
    agents: list[str] = []
    branches: list[BranchInfo] = []
    title: str = ""  # human title of the task the swarm is solving
    description: str = ""  # 1-3 sentences: what the swarm is asked to do
    agent_roles: dict[str, str] = {}  # agent_id -> short role description (Spanish)
    injected_fault: str | None = None  # demo only: plain description of the fault injected, None if clean run
    autoheal: bool = False  # autonomous mode: no human in the loop
    llm: str = "mock"  # "mock" | "claude"
    heal: list[HealAttempt] = []  # autonomous correction attempts, in order
    active_branch: str = "main"  # branch whose result the system continues with (the healed one after autoheal)


class RunSnapshot(BaseModel):
    run: RunInfo
    events: list[Event] = Field(default_factory=list)  # all branches
