"""Agent runtime: primitives that record Events, a pluggable LLM adapter and counterfactual replay.

A scenario is an async function `scenario(rt) -> final_output` that only talks to agents through `Runtime` primitives.
Every primitive records events with a stable `key` (unique within a branch) and returns the last recorded Event,
so the scenario can use `ev.output` as the value and `ev.id` as a causal parent.

Replay: a Runtime built with `original` (events of the branch being forked) and `override={key: value}` copies every
original event that is not a causal descendant of the overridden key, intervenes on that key and re-executes the rest.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from app.models import (
    ErrorEvidence,
    EvalResult,
    Event,
    EventType,
    Intervention,
    Tokens,
    ToolInfo,
)

# Events whose output is the *input* of the next step; overriding them means correcting an input.
_INPUT_TYPES = {EventType.LLM_CALL, EventType.TOOL_CALL, EventType.MESSAGE_SENT}


def estimate_tokens(value: Any) -> int:
    """Deterministic ~4 chars/token estimate."""
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return max(1, (len(text) + 3) // 4)


@dataclass
class LLMResult:
    output: Any
    tokens: Tokens
    latency_ms: float


class LLM(Protocol):
    """Adapter interface. A real client implements this and ignores `mock`."""

    async def complete(
        self, agent: str, prompt: str, context: list[str], mock: Callable[[], Any] | None
    ) -> LLMResult: ...


class MockLLM:
    """Deterministic stand-in: the scenario supplies the answer via `mock`; tokens and latency are derived from sizes."""

    async def complete(
        self, agent: str, prompt: str, context: list[str], mock: Callable[[], Any] | None
    ) -> LLMResult:
        if mock is None:
            raise ValueError(f"MockLLM needs a mock response for agent {agent!r}")
        output = mock()
        tokens = Tokens(input=estimate_tokens(prompt) + sum(estimate_tokens(c) for c in context),
                        output=estimate_tokens(output))
        return LLMResult(output=output, tokens=tokens, latency_ms=float(250 + 4 * tokens.output))


def descendants(events: list[Event], event_id: str) -> set[str]:
    """Ids of all causal descendants of event_id (excluding itself)."""
    children: dict[str, list[str]] = {}
    for e in events:
        for p in e.parents:
            children.setdefault(p, []).append(e.id)
    seen: set[str] = set()
    stack = list(children.get(event_id, []))
    while stack:
        eid = stack.pop()
        if eid not in seen:
            seen.add(eid)
            stack.extend(children.get(eid, []))
    return seen


class Runtime:
    def __init__(
        self,
        run_id: str,
        branch_id: str = "main",
        llm: LLM | None = None,
        emit: Callable[[Event], None] | None = None,
        step_delay_ms: int = 0,
        original: list[Event] | None = None,
        override: dict[str, Any] | None = None,
        note: str = "",
    ):
        self.run_id = run_id
        self.branch_id = branch_id
        self.llm_client: LLM = llm or MockLLM()
        self.emit = emit or (lambda e: None)
        self.step_delay_ms = step_delay_ms
        self.override = override or {}
        self.note = note
        self.events: list[Event] = []
        self.memory: dict[str, tuple[Any, str]] = {}  # shared blackboard: key -> (value, writer event id)
        self._last_checkpoint: dict[str, str] = {}
        self._keys: set[str] = set()

        # Original events that can be copied as-is: everything not downstream of an overridden key.
        self._reusable: dict[str, Event] = {}
        self._original = {e.key: e for e in original or []}
        if original:
            by_key = self._original
            dirty: set[str] = set()
            for k in self.override:
                if k in by_key:
                    dirty.add(by_key[k].id)
                    dirty |= descendants(original, by_key[k].id)
            self._reusable = {e.key: e for e in original if e.id not in dirty}

    # ---- core ----------------------------------------------------------------

    async def _record(
        self,
        agent: str,
        key: str,
        type: EventType,
        parents: list[str],
        run: Callable[[], Awaitable[dict[str, Any]]],
        **fields: Any,
    ) -> Event:
        """Record one event. `fields` are known up-front (input, prompt, tool...); `run` executes the step and
        returns the remaining fields (output, tokens, latency_ms, eval, error)."""
        if key in self._keys:
            raise ValueError(f"duplicate event key {key!r} in branch {self.branch_id}")
        self._keys.add(key)

        orig = self._reusable.get(key)
        if orig is not None:
            # Copied from the original: no delay, no cost.
            data = orig.model_dump(include={"input", "output", "prompt", "context", "tool", "eval", "error"})
            data.update(tokens=Tokens(), latency_ms=0.0, reused_from=orig.id)
        elif key in self.override:
            await self._sleep()
            after = self.override[key]
            # The step is not executed: the corrected value replaces it.
            before = self._original[key].output if key in self._original else None
            data = dict(fields, output=after, tokens=Tokens(), latency_ms=0.0,
                        intervention=Intervention(kind="correct_input" if type in _INPUT_TYPES else "correct_output",
                                                  before=before, after=after, note=self.note))
        else:
            await self._sleep()
            data = dict(fields, **await run())

        ev = Event(
            id=f"{self.run_id}:{self.branch_id}:{len(self.events)}",
            run_id=self.run_id,
            branch_id=self.branch_id,
            key=key,
            seq=len(self.events),
            ts=time.time(),
            agent_id=agent,
            session_id=f"{self.run_id}:{self.branch_id}:{agent}",
            type=type,
            parents=list(dict.fromkeys(parents)),
            checkpoint_id=self._last_checkpoint.get(agent),
            **data,
        )
        self.events.append(ev)
        self.emit(ev)
        return ev

    async def _sleep(self) -> None:
        if self.step_delay_ms > 0:
            await asyncio.sleep(self.step_delay_ms / 1000)

    @staticmethod
    async def _value(**fields: Any) -> dict[str, Any]:
        return fields

    # ---- primitives ----------------------------------------------------------

    async def llm(
        self,
        agent: str,
        key: str,
        prompt: str,
        parents: list[str],
        context: list[str] | None = None,
        mock: Callable[[], Any] | None = None,
    ) -> Event:
        """llm_call (output = prompt actually sent) + llm_response (key = `key`)."""
        context = context or []
        call = await self._record(agent, f"{key}.call", EventType.LLM_CALL, parents,
                                  lambda: self._value(output=prompt, latency_ms=0.0), input=prompt, prompt=prompt, context=context)
        sent_prompt = call.output if isinstance(call.output, str) else json.dumps(call.output)

        async def run() -> dict[str, Any]:
            r = await self.llm_client.complete(agent, sent_prompt, context, mock)
            return {"output": r.output, "tokens": r.tokens, "latency_ms": r.latency_ms}

        return await self._record(agent, key, EventType.LLM_RESPONSE, [call.id], run,
                                  input=sent_prompt, prompt=sent_prompt, context=context)

    async def tool(
        self,
        agent: str,
        key: str,
        name: str,
        args: dict[str, Any],
        fn: Callable[[dict[str, Any]], Any],
        parents: list[str],
        latency_ms: float = 120.0,
    ) -> Event:
        """tool_call (output = args) + tool_response (key = `key`)."""
        call = await self._record(agent, f"{key}.call", EventType.TOOL_CALL, parents,
                                  lambda: self._value(output=args, latency_ms=0.0),
                                  input=args, tool=ToolInfo(name=name, args=args))
        call_args = call.output if isinstance(call.output, dict) else args
        return await self._record(agent, key, EventType.TOOL_RESPONSE, [call.id],
                                  lambda: self._value(output=fn(call_args), latency_ms=latency_ms),
                                  input=call_args, tool=ToolInfo(name=name, args=call_args))

    async def send(self, src: str, dst: str, key: str, msg: Any, parents: list[str]) -> Event:
        """message_sent (src) + message_received (dst). Returns the received event (what dst depends on)."""
        sent = await self._record(src, f"{key}.sent", EventType.MESSAGE_SENT, parents,
                                  lambda: self._value(output=msg, latency_ms=5.0), input={"to": dst, "msg": msg})
        return await self._record(dst, f"{key}.received", EventType.MESSAGE_RECEIVED, [sent.id],
                                  lambda: self._value(output=sent.output, latency_ms=5.0),
                                  input={"from": src, "msg": sent.output})

    async def memory_write(self, agent: str, key: str, mem_key: str, value: Any, parents: list[str]) -> Event:
        ev = await self._record(agent, key, EventType.MEMORY_WRITE, parents,
                                lambda: self._value(output=value, latency_ms=2.0), input={"key": mem_key, "value": value})
        self.memory[mem_key] = (ev.output, ev.id)
        return ev

    async def memory_read(self, agent: str, key: str, mem_key: str, parents: list[str]) -> Event:
        """The writer of the value becomes a parent automatically (cross-agent dependency through memory)."""
        value, writer = self.memory.get(mem_key, (None, None))
        return await self._record(agent, key, EventType.MEMORY_READ, parents + ([writer] if writer else []),
                                  lambda: self._value(output=value, latency_ms=2.0), input={"key": mem_key})

    async def checkpoint(self, agent: str, key: str, state: dict[str, Any], parents: list[str]) -> Event:
        ev = await self._record(agent, key, EventType.CHECKPOINT, parents,
                                lambda: self._value(output=state, latency_ms=1.0), input={"agent": agent})
        self._last_checkpoint[agent] = ev.id
        return ev

    async def evaluate(
        self,
        agent: str,
        key: str,
        parents: list[str],
        check: Callable[[], tuple[Any, EvalResult, ErrorEvidence | None]],
        input: Any = None,
    ) -> Event:
        """`check()` -> (output, eval result, error evidence if a failure was detected)."""

        async def run() -> dict[str, Any]:
            output, result, error = check()
            return {"output": output, "eval": result, "error": error, "latency_ms": 30.0}

        return await self._record(agent, key, EventType.EVALUATION, parents, run, input=input)


Scenario = Callable[[Runtime], Awaitable[Any]]
