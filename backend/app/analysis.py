"""Pure analysis over a list of events of ONE branch (plus the original branch when comparing).

Owned by the `analysis` worker. No I/O, no globals: every function takes events and returns models.
"""

from __future__ import annotations

import json
import re
from collections import deque
from typing import Any

from app.models import (
    AgentMetrics,
    Analysis,
    Comparison,
    EdgeKind,
    Event,
    EventAnalysis,
    EventStatus,
    EventType,
    RollbackPreview,
    RootCause,
    Trace,
    TraceStep,
)

TAINTED = {EventStatus.PROPAGATED, EventStatus.ROOT_CANDIDATE, EventStatus.ROOT_CONFIRMED}
# Types where a value can enter the system "from outside" the causal graph.
SOURCE_TYPES = {EventType.TOOL_RESPONSE, EventType.LLM_RESPONSE}


# ---------------------------------------------------------------- helpers


def _dumps(v: Any) -> str:
    return json.dumps(v, default=str, ensure_ascii=False)


def _fmt(v: Any) -> str:
    return v if isinstance(v, str) else _dumps(v)


def _value_pattern(v: Any) -> re.Pattern:
    if isinstance(v, str):
        # Match the string's content, not its quotes, so it is found inside longer texts.
        return re.compile(re.escape(_dumps(v)[1:-1]))
    s = re.escape(_dumps(v))
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        # Numeric boundaries: 0.92 must not match inside 10.92 or 0.925.
        return re.compile(rf"(?<![\d.]){s}(?!\d)")
    return re.compile(s)


def _carried(e: Event) -> Any:
    # Call-type events usually have no output; what they carry is their input (prompt/args).
    return e.output if e.output is not None else e.input


def _edge(p: str, c: str) -> str:
    return f"{p}->{c}"


def _children(events: list[Event]) -> dict[str, list[str]]:
    ids = {e.id for e in events}
    ch: dict[str, list[str]] = {e.id: [] for e in events}
    for e in events:
        for p in e.parents:
            if p in ids:
                ch[p].append(e.id)
    return ch


def _descendants(start: str, children: dict[str, list[str]]) -> set[str]:
    """Strict descendants of `start` (excluding start)."""
    seen: set[str] = set()
    q = deque(children.get(start, []))
    while q:
        x = q.popleft()
        if x in seen:
            continue
        seen.add(x)
        q.extend(children.get(x, []))
    return seen


def _ancestors(start: str, by_id: dict[str, Event]) -> set[str]:
    seen: set[str] = set()
    q = deque(by_id[start].parents)
    while q:
        x = q.popleft()
        if x in seen or x not in by_id:
            continue
        seen.add(x)
        q.extend(by_id[x].parents)
    return seen


def _tokens(e: Event) -> int:
    return (e.tokens.input + e.tokens.output) if e.tokens else 0


def _label(e: Event) -> str:
    name = f" {e.tool.name}" if e.tool else ""
    return f"{e.agent_id}/{e.type}{name} (#{e.seq})"


# ---------------------------------------------------------------- analyze


def analyze(
    events: list[Event],
    upto_seq: int | None = None,
    confirmed_keys: frozenset[str] = frozenset(),
    reexecuted_keys: frozenset[str] = frozenset(),
) -> Analysis:
    """confirmed_keys: keys whose intervention in some counterfactual made the detection pass (-> root_confirmed).
    reexecuted_keys: keys re-executed by any counterfactual of this branch (-> invalidated=True)."""
    events = sorted(events, key=lambda e: e.seq)
    run_id = events[0].run_id if events else ""
    branch_id = events[0].branch_id if events else ""
    visible = [e for e in events if upto_seq is None or e.seq <= upto_seq]
    by_id = {e.id: e for e in visible}
    children = _children(visible)

    detections = [e for e in visible if e.error is not None]

    # 2. Taint: walk ancestors of each detection, mark those carrying a bad value.
    tainted: dict[str, list[str]] = {}  # event id -> bad values found (formatted)
    detected_by: dict[str, Event] = {}  # event id -> detection that tainted it
    for d in detections:
        bad = [v for v in [d.error.observed, *d.error.taint_values] if v is not None]
        pats = [(_fmt(v), _value_pattern(v)) for v in bad]
        tainted.setdefault(d.id, [])
        detected_by.setdefault(d.id, d)
        for aid in _ancestors(d.id, by_id):
            text = _dumps(_carried(by_id[aid]))
            hits = [label for label, p in pats if p.search(text)]
            if hits:
                prev = tainted.setdefault(aid, [])
                prev.extend(h for h in hits if h not in prev)
                detected_by.setdefault(aid, d)

    # 3. Root candidates: tainted with no tainted parent.
    root_ids = [eid for eid in tainted if not any(p in tainted for p in by_id[eid].parents)]
    raw: dict[str, float] = {}
    root_evidence: dict[str, list[str]] = {}
    for rid in root_ids:
        e = by_id[rid]
        d = detected_by[rid]
        ev = []
        if rid == d.id:
            score = 0.3
            ev.append("El error se detectó aquí y ningún evento previo contiene los valores erróneos")
        else:
            vals = ", ".join(tainted[rid])
            ev.append(f"Su salida contiene {vals}, señalado como erróneo por la detección en {_label(d)}")
            ev.append("Ninguno de sus padres contiene valores erróneos: el valor aparece por primera vez aquí")
            if e.type in SOURCE_TYPES:
                score = 0.9
                kind = "una herramienta" if e.type == EventType.TOOL_RESPONSE else "un LLM"
                ev.append(f"Es una respuesta de {kind}: el valor entra al sistema en este punto")
            else:
                score = 0.6
            # A tainted ancestor further up suggests the chain was merely interrupted, not a new origin.
            if any(a in tainted for a in _ancestors(rid, by_id)):
                score *= 0.4
                ev.append("Tiene ancestros contaminados más arriba: podría ser solo propagación")
        raw[rid] = score
        root_evidence[rid] = ev
    total_raw = sum(raw.values())
    confidence: dict[str, float] = {}
    for rid, s in raw.items():
        # Share the confidence among competing candidates.
        confidence[rid] = round(s * s / total_raw, 2) if total_raw else 0.0
        if len(raw) > 1:
            root_evidence[rid].append(f"Hay {len(raw)} candidatos a causa raíz: confianza repartida")
        if by_id[rid].key in confirmed_keys:
            confidence[rid] = 1.0
            root_evidence[rid].append(
                "Confirmada: una rama contrafactual que corrigió este evento hizo pasar la evaluación"
            )

    # Suspect: causal descendants of a root that are not tainted.
    suspect_of: dict[str, str] = {}
    for rid in root_ids:
        for x in _descendants(rid, children):
            if x not in tainted:
                suspect_of.setdefault(x, rid)

    # 4. Status per event.
    result: dict[str, EventAnalysis] = {}
    for e in events:
        if e.id not in by_id:
            result[e.id] = EventAnalysis(
                status=EventStatus.PENDING, evidence=["Aún no ejecutado en este punto de la línea de tiempo"]
            )
            continue
        ev: list[str] = []
        conf = None
        if e.intervention is not None:
            status = EventStatus.INTERVENED
            iv = e.intervention
            ev.append(f"Intervención ({iv.kind}): {_fmt(iv.before)} → {_fmt(iv.after)}")
            if iv.note:
                ev.append(iv.note)
        elif e.id in confidence:
            confirmed = e.key in confirmed_keys
            status = EventStatus.ROOT_CONFIRMED if confirmed else EventStatus.ROOT_CANDIDATE
            conf = confidence[e.id]
            ev.extend(root_evidence[e.id])
        elif e.id in tainted:
            status = EventStatus.PROPAGATED
            if e.error is not None:
                err = e.error
                ev.append(f"Detección ({err.kind}): {err.message}")
                if err.field is not None or err.expected is not None or err.observed is not None:
                    ev.append(
                        f"Campo {err.field or '?'}: esperado {_fmt(err.expected)}, observado {_fmt(err.observed)}"
                    )
            if tainted[e.id]:
                ev.append(f"Contiene el valor erróneo {', '.join(tainted[e.id])}")
            src = [by_id[p] for p in e.parents if p in tainted]
            for p in src:
                cross = " (cruza de agente)" if p.agent_id != e.agent_id else ""
                ev.append(f"Recibe el error de {_label(p)}{cross}")
        elif e.id in suspect_of:
            status = EventStatus.SUSPECT
            ev.append(
                f"Depende causalmente de la causa raíz {_label(by_id[suspect_of[e.id]])}, "
                "pero su salida no contiene los valores erróneos: contaminación potencial"
            )
        elif e.eval is not None and e.eval.passed:
            status = EventStatus.VALIDATED
            ev.append(f"Evaluación aprobada{': ' + e.eval.detail if e.eval.detail else ''}")
        else:
            status = EventStatus.UNKNOWN
            if detections:
                ev.append("Sin relación causal conocida con el error detectado")
            else:
                ev.append("Sin errores detectados ni evaluación que lo valide")
        invalidated = e.key in reexecuted_keys
        if invalidated:
            ev.append("Invalidado: re-ejecutado en una rama contrafactual")
        result[e.id] = EventAnalysis(status=status, invalidated=invalidated, confidence=conf, evidence=ev)

    # 5. Edges.
    edges: dict[str, EdgeKind] = {}
    all_ids = {e.id for e in events}
    for e in events:
        for p in e.parents:
            if p not in all_ids:
                continue
            kind = EdgeKind.CAUSAL
            if p in tainted and e.id in tainted:
                kind = EdgeKind.CONFIRMED
            elif (p in tainted or p in suspect_of) and e.id in suspect_of:
                kind = EdgeKind.POTENTIAL
            edges[_edge(p, e.id)] = kind

    roots = [
        RootCause(
            event_id=rid,
            agent_id=by_id[rid].agent_id,
            confidence=confidence[rid],
            confirmed=by_id[rid].key in confirmed_keys,
            evidence=root_evidence[rid],
        )
        for rid in root_ids
    ]
    roots.sort(key=lambda r: (not r.confirmed, -r.confidence, by_id[r.event_id].seq))

    return Analysis(
        run_id=run_id,
        branch_id=branch_id,
        upto_seq=upto_seq,
        events=result,
        edges=edges,
        detections=[d.id for d in detections],
        root_causes=roots,
    )


# ---------------------------------------------------------------- trace


def backward_trace(events: list[Event], from_event: str, confirmed_keys: frozenset[str] = frozenset()) -> Trace:
    by_id = {e.id: e for e in events}
    if from_event not in by_id:
        raise KeyError(from_event)
    seen = {from_event}
    steps = [TraceStep(depth=0, event_ids=[from_event], edges=[])]
    frontier = [from_event]
    while frontier:
        nxt: list[str] = []
        walked: list[str] = []
        for c in frontier:
            for p in by_id[c].parents:
                if p not in by_id:
                    continue
                if p not in seen:
                    seen.add(p)
                    nxt.append(p)
                if p in nxt:
                    walked.append(_edge(p, c))
        if not nxt:
            break
        nxt.sort(key=lambda x: by_id[x].seq)
        steps.append(TraceStep(depth=len(steps), event_ids=nxt, edges=walked))
        frontier = nxt
    a = analyze(events, confirmed_keys=confirmed_keys)
    roots = [r for r in a.root_causes if r.event_id in seen]
    return Trace(
        run_id=by_id[from_event].run_id,
        branch_id=by_id[from_event].branch_id,
        from_event=from_event,
        steps=steps,
        root_causes=roots,
    )


# ---------------------------------------------------------------- rollback


def rollback_preview(events: list[Event], event_id: str) -> RollbackPreview:
    events = sorted(events, key=lambda e: e.seq)
    by_id = {e.id: e for e in events}
    if event_id not in by_id:
        raise KeyError(event_id)
    target = by_id[event_id]

    checkpoints = [
        e for e in events if e.type == EventType.CHECKPOINT and e.agent_id == target.agent_id and e.seq < target.seq
    ]
    if checkpoints:
        checkpoint_id = checkpoints[-1].id
    else:
        checkpoint_id = target.checkpoint_id

    inv = {event_id} | _descendants(event_id, _children(events))
    invalidated = [e.id for e in events if e.id in inv]
    preserved = [e.id for e in events if e.id not in inv]
    agents: list[str] = []
    for i in invalidated:
        if by_id[i].agent_id not in agents:
            agents.append(by_id[i].agent_id)
    total = len(events)
    return RollbackPreview(
        run_id=target.run_id,
        branch_id=target.branch_id,
        target_event=event_id,
        checkpoint_id=checkpoint_id,
        invalidated=invalidated,
        preserved=preserved,
        affected_agents=agents,
        reexecutions=len(invalidated),
        full_restart_events=total,
        estimated_savings_pct=round(100 * (1 - len(invalidated) / total), 1) if total else 0.0,
        estimated_tokens_saved=sum(_tokens(by_id[i]) for i in preserved),
    )


# ---------------------------------------------------------------- compare


def _final_output(events: list[Event]) -> Any:
    # The "final product" is the last real output (checkpoints and evaluations are bookkeeping).
    for e in sorted(events, key=lambda e: e.seq, reverse=True):
        if e.type not in (EventType.CHECKPOINT, EventType.EVALUATION) and e.output is not None:
            return e.output
    return None


def compare(original: list[Event], counterfactual: list[Event]) -> Comparison:
    orig = {e.key: e for e in sorted(original, key=lambda e: e.seq)}
    cf = {e.key: e for e in sorted(counterfactual, key=lambda e: e.seq)}
    reused, changed, reexecuted = [], [], []
    for key, e in cf.items():
        if key not in orig:
            continue
        if e.reused_from is not None:
            reused.append(key)
        else:
            reexecuted.append(key)
            if _dumps(e.output) != _dumps(orig[key].output):
                changed.append(key)
    return Comparison(
        run_id=(original or counterfactual)[0].run_id if (original or counterfactual) else "",
        original=original[0].branch_id if original else "",
        counterfactual=counterfactual[0].branch_id if counterfactual else "",
        reused=reused,
        changed=changed,
        reexecuted=reexecuted,
        only_original=[k for k in orig if k not in cf],
        only_counterfactual=[k for k in cf if k not in orig],
        final_original=_final_output(original),
        final_counterfactual=_final_output(counterfactual),
    )


# ---------------------------------------------------------------- metrics


def _branch_passed(events: list[Event]) -> bool:
    evals = [e for e in sorted(events, key=lambda e: e.seq) if e.type == EventType.EVALUATION and e.eval]
    return bool(evals) and evals[-1].eval.passed


def confirmed_keys_from(branches: dict[str, list[Event]]) -> frozenset[str]:
    """Keys intervened in a counterfactual whose final evaluation passed (helper for the run store)."""
    keys: set[str] = set()
    for evs in branches.values():
        if _branch_passed(evs):
            keys.update(e.key for e in evs if e.intervention is not None)
    return frozenset(keys)


def reexecuted_keys_from(branches: dict[str, list[Event]]) -> frozenset[str]:
    """Keys re-executed (not reused) by any counterfactual (helper for the run store)."""
    return frozenset(e.key for evs in branches.values() for e in evs if e.reused_from is None)


def agent_metrics(original: list[Event], branches: dict[str, list[Event]]) -> list[AgentMetrics]:
    """branches: counterfactual branch_id -> its events (used for corrected / recovery cost)."""
    confirmed = confirmed_keys_from(branches)
    a = analyze(original, confirmed_keys=confirmed)
    by_id = {e.id: e for e in original}
    children = _children(original)
    st = {eid: ea.status for eid, ea in a.events.items()}

    agents: list[str] = []
    for e in sorted(original, key=lambda e: e.seq):
        if e.agent_id not in agents:
            agents.append(e.agent_id)
    m = {ag: AgentMetrics(agent_id=ag) for ag in agents}
    impact: dict[str, set[str]] = {ag: set() for ag in agents}  # union so overlapping roots don't double count

    for r in a.root_causes:
        m[r.agent_id].originated += 1
        if r.confirmed:
            m[r.agent_id].corrected += 1
        impact[r.agent_id].add(r.event_id)
        impact[r.agent_id].update(
            x for x in _descendants(r.event_id, children) if st[x] in TAINTED or st[x] == EventStatus.SUSPECT
        )

    propagators: set[str] = set()
    for e in original:
        if st[e.id] in (EventStatus.PROPAGATED, EventStatus.SUSPECT):
            if any(p in by_id and st[p] in TAINTED and by_id[p].agent_id != e.agent_id for p in e.parents):
                m[e.agent_id].received += 1
        for p in e.parents:
            if a.edges.get(_edge(p, e.id)) == EdgeKind.CONFIRMED and by_id[p].agent_id != e.agent_id:
                propagators.add(p)
    for p in propagators:
        m[by_id[p].agent_id].propagated += 1
    for d in a.detections:
        m[by_id[d].agent_id].detected += 1

    for evs in branches.values():
        owners = {e.agent_id for e in evs if e.intervention is not None}
        if not owners:
            continue
        redone = [e for e in evs if e.reused_from is None]
        for ag in owners:
            mm = m.setdefault(ag, AgentMetrics(agent_id=ag))
            mm.recovery_cost_events += len(redone)
            mm.recovery_cost_tokens += sum(_tokens(e) for e in redone)

    total = len(original)
    for ag, ids in impact.items():
        m[ag].causal_impact = round(len(ids) / total, 3) if total else 0.0
    return list(m.values())
