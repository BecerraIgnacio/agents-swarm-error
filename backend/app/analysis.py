"""Pure analysis over a list of events of ONE branch (plus the original branch when comparing).

Owned by the `analysis` worker. No I/O, no globals: every function takes events and returns models.
"""

from app.models import (
    AgentMetrics,
    Analysis,
    Comparison,
    Event,
    RollbackPreview,
    Trace,
)


def analyze(
    events: list[Event],
    upto_seq: int | None = None,
    confirmed_keys: frozenset[str] = frozenset(),
    reexecuted_keys: frozenset[str] = frozenset(),
) -> Analysis:
    """confirmed_keys: keys whose intervention in some counterfactual made the detection pass (-> root_confirmed).
    reexecuted_keys: keys re-executed by any counterfactual of this branch (-> invalidated=True)."""
    raise NotImplementedError


def backward_trace(events: list[Event], from_event: str) -> Trace:
    raise NotImplementedError


def rollback_preview(events: list[Event], event_id: str) -> RollbackPreview:
    raise NotImplementedError


def compare(original: list[Event], counterfactual: list[Event]) -> Comparison:
    raise NotImplementedError


def agent_metrics(original: list[Event], branches: dict[str, list[Event]]) -> list[AgentMetrics]:
    """branches: counterfactual branch_id -> its events (used for corrected / recovery cost)."""
    raise NotImplementedError
