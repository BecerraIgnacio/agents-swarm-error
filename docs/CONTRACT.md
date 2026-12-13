# Contract

Single source of truth between backend workers and frontend workers.
Types: `backend/app/models.py` ⇄ `frontend/src/types.ts` (keep 1:1, snake_case on the wire).

## Layout

```
backend/   FastAPI + uv.   app/models.py (contract) · app/analysis.py (pure analysis) · app/runtime.py (agent runtime + replay)
           app/scenarios/demo.py (deterministic demo) · app/store.py (in-memory run store + pub/sub) · app/main.py (HTTP + SSE)
frontend/  React + TS + Vite + pnpm. @xyflow/react, zustand. Layout propio por columnas (ver src/graph/layout.ts).
           src/types.ts · src/api.ts · src/store.ts (shared, owned by lead) · src/graph/* · src/timeline/* · src/panels/*
```

Dev: backend `cd backend && uv run uvicorn app.main:app --reload --port 8000`;
frontend `cd frontend && pnpm dev` (Vite proxies `/api` → `http://localhost:8000`).

## HTTP API (all under `/api`)

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/health` | | `{ok: true}` |
| POST | `/demo/start` | `{inject_error?: bool = true, step_delay_ms?: int = 400}` | `RunInfo` (run starts in background, events stream over SSE) |
| GET | `/runs` | | `RunInfo[]` |
| GET | `/runs/{run_id}` | | `RunSnapshot` (all events of all branches) |
| GET | `/runs/{run_id}/analysis?branch=main&upto_seq=N` | | `Analysis` (upto_seq optional) |
| GET | `/runs/{run_id}/trace?branch=main&from_event=ID` | | `Trace` |
| GET | `/runs/{run_id}/rollback/preview?branch=main&event_id=ID` | | `RollbackPreview` |
| POST | `/runs/{run_id}/rollback?branch=main` | `RollbackRequest` | `BranchInfo` (new counterfactual branch, re-executes in background, streams over SSE) |
| GET | `/runs/{run_id}/compare?original=main&counterfactual=B` | | `Comparison` |
| GET | `/runs/{run_id}/metrics` | | `AgentMetrics[]` (original = main, uses all counterfactual branches) |

## SSE: `GET /api/runs/{run_id}/stream`

On connect the server first replays everything already recorded (so late subscribers converge), then streams live.
Each message is `event: <name>` + `data: <json>`:

| name | data | when |
|---|---|---|
| `event` | `Event` | every recorded event, any branch |
| `analysis` | `Analysis` | after each event, for that event's branch (full, no upto_seq) |
| `branch` | `BranchInfo` | branch created or status changed |
| `run` | `RunInfo` | run status changed |

Frontend rule: **never hardcode results**. Everything shown comes from these payloads.

## Analysis semantics (backend `app/analysis.py`)

Given the events of one branch (optionally only `seq <= upto_seq`; later events are `pending`):

1. **Detections**: events with `error != null`. If none → every executed event is `validated` if it has `eval.passed == true`, else `unknown`; no roots.
2. **Taint**: bad values = `error.observed` ∪ `error.taint_values`. From each detection walk `parents` backwards; an ancestor whose `output` (JSON-serialized) contains any bad value (`json.dumps(v)`) is **tainted**. The detection itself is tainted.
3. **Root candidates**: tainted events none of whose parents are tainted. Confidence = heuristic in [0,1]
   (higher when the value first appears in a tool_response / llm_response with no tainted input; lower when several candidates).
   `root_confirmed` only when a counterfactual branch that intervened on that event's `key` ends with the detection's eval passing
   (pass the counterfactual events via the run store — `analyze` may receive an optional `confirmed_keys: set[str]`).
4. **Status**: root → `root_candidate|root_confirmed`; tainted non-root (incl. the detection itself) → `propagated`;
   causal descendants of a root that are not tainted → `suspect`; events with `eval.passed` and not tainted/suspect → `validated`;
   events with `intervention` → `intervened`; everything else executed → `unknown`.
5. **Edges**: parent→child both tainted → `confirmed`; parent tainted/suspect → child suspect → `potential`; else `causal`.
6. **invalidated**: in branch `main`, events re-executed by any counterfactual branch (`rollback` happened) get `invalidated=true`.

Backward trace: BFS over `parents` from `from_event`; step k = events at distance k, crossing agents freely.

Rollback preview: checkpoint = latest `checkpoint` event of the target's agent with seq < target.seq (or `target.checkpoint_id`);
invalidated = target + all causal descendants; preserved = the rest; reexecutions = len(invalidated);
savings = 1 - reexecutions / total; tokens saved = sum tokens of preserved.

## Runtime + replay semantics (backend `app/runtime.py`)

- A scenario is plain Python using `Runtime` primitives: `rt.llm(agent, prompt, ...)`, `rt.tool(agent, name, args, fn)`,
  `rt.send(src, dst, msg)` (emits message_sent + message_received), `rt.memory_read/write`, `rt.checkpoint(agent)`, `rt.evaluate(agent, ...)`.
  Each primitive records `Event`s with a stable `key` and returns the output. `parents` are passed explicitly (event ids).
- "LLM" in the demo is a deterministic function (`MockLLM`); swapping in a real LLM client later must only change the scenario/LLM adapter.
- **Counterfactual replay** = re-run the scenario on a new branch with `override = {key: corrected_output}`.
  Events whose key is not a causal descendant of the overridden key in the original are **copied** (`reused_from` set, new id, no delay, zero cost).
  The overridden event gets `intervention` set. Everything downstream is re-executed. The original branch is never mutated.

## Demo scenario (deterministic)

Agents: `planner`, `researcher`, `analyst`, `writer`, `reviewer`.
Task: "Market report: EU revenue of ACME in USD". Planner splits into (a) revenue in EUR, (b) EUR→USD rate, (c) competitor note.
Researcher tool calls: `finance_db.revenue` → 120 (M EUR, correct), `fx.rate` → **0.92 injected** (correct 1.08), `news.search` (independent, correct).
Researcher writes memory; analyst reads memory, computes 120×rate; writer drafts report using analyst result + competitor note; reviewer evaluation
recomputes and fails: `error={kind:"wrong_value", field:"revenue_usd", expected:129.6, observed:110.4}`. Checkpoints after each agent finishes its step.
Reviewer's error: `observed: 110.4, taint_values: [0.92]` (the reviewer recomputed and flags the suspicious operand).
Expected analysis: fx tool_response = root (0.92 first appears there with no tainted parent) → researcher memory_write → analyst memory_read /
llm → analyst message → writer → reviewer detection all `propagated` (orange); competitor-note path and revenue path → `validated`/`unknown`;
writer events that depend on the tainted analyst output but don't contain the values → `suspect` (yellow).
Rollback on the fx tool_response with corrected 1.08 → counterfactual branch re-executes only the downstream events, review passes → root becomes `root_confirmed`.

## Autonomous mode (autoheal) — v1.1

Goal: no human anywhere in the loop. **detect → identify source → correct → continue.**

- `POST /api/demo/start` body adds: `fault: "fx" | "revenue" | "calc" | null` (which fault to inject; `inject_error=false` ⇒ none; default `"fx"`),
  `autoheal: bool = false`, `llm: "mock" | "claude" = "mock"`.
- Faults (demo scenario): `fx` = fx.rate tool returns 0.92 instead of 1.08 · `revenue` = finance_db returns a wrong EUR revenue ·
  `calc` = analyst's LLM step makes an arithmetic mistake (root is an `llm_response`, not a tool). Each must be detectable by the reviewer
  with independent evidence, and its evidence must carry what is needed to propose a fix.
- `backend/app/healing.py` owns the loop (`async def autoheal(...)`), generic over scenarios:
  when a branch finishes with a detection: `analyze` → take root candidates by confidence → ask a **Corrector** for a corrected output →
  create a counterfactual branch exactly like `POST /rollback` → wait for it → if its evaluation passes: attempt `healed`, root becomes
  `root_confirmed`, `RunInfo.active_branch` = that branch (the system continues with it); else `failed` and try the next candidate
  (max 3 attempts). Every step is published (`run` SSE message carries `heal`), nothing waits for a human.
- **Corrector** protocol (`app/healing.py`):
  ```python
  class Corrector(Protocol):
      async def correct(self, root: Event, detection: Event, events: list[Event]) -> tuple[Any, str] | None:
          """Corrected output for `root` and a Spanish one-line explanation; None if it cannot propose one."""
  ```
  `EvidenceCorrector` (mock mode): asks the scenario (`scenario.correct(root, detection, events)`), which derives the fix from evidence the
  evaluator gathered independently (e.g. the reference rate it fetched). It must NOT use `known_good`.
  `ClaudeCorrector` (`app/llm_claude.py`, llm="claude"): asks a real LLM with the root event, its inputs, the detection's evidence.
- `app/llm_claude.py`: `ClaudeCLILLM` implements the `LLM` adapter with `claude -p` (no API key on these machines), returning JSON the
  scenario can use. Real-LLM runs are slow (seconds per call): `step_delay_ms` is irrelevant there.
