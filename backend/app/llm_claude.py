"""Real LLM backends on top of the `claude -p` CLI (logged in on the machine; no API key, no SDK, no HTTP).

- `ClaudeCLILLM`: the runtime's `LLM` adapter. Every `rt.llm(...)` becomes one `claude -p` call that must answer JSON.
- `ClaudeCorrector`: the autoheal `Corrector`. Given the root event and the detection's evidence it proposes the
  corrected output for the root, with a one-line Spanish explanation.

About `mock`: the scenario passes `mock` so `MockLLM` can answer deterministically. Here it is called ONLY to learn the
*shape* the scenario expects (keys, nesting, value types); `_shape` turns it into a skeleton where every value is
replaced by its type name ("number", "string"...), so none of the mock's values ever reach the model.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
import time
from collections.abc import Callable
from typing import Any

from app.models import Event, Tokens
from app.runtime import LLMResult, estimate_tokens

log = logging.getLogger(__name__)

DEFAULT_MODEL = "haiku"
DEFAULT_TIMEOUT_S = 90.0

_SYSTEM = ("You are one agent inside an automated multi-agent pipeline. Another program parses your reply: answer with a "
           "single JSON value and nothing else (no prose, no markdown fences). Do not invent data that is not in the input.")


class ClaudeError(RuntimeError):
    """The CLI failed, timed out, or its answer did not have the required JSON shape."""


# ---- shape of the expected answer --------------------------------------------------------------------------------

def _shape(value: Any) -> Any:
    """Type skeleton of a value: same keys and nesting, every leaf replaced by its type name (no values leak)."""
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    return "null" if value is None else "any"


def _conforms(value: Any, shape: Any) -> bool:
    """value has every key of the skeleton (recursively) and numbers where numbers are expected."""
    if isinstance(shape, dict):
        return isinstance(value, dict) and all(k in value and _conforms(value[k], s) for k, s in shape.items())
    if isinstance(shape, list):
        return isinstance(value, list) and (not shape or all(_conforms(v, shape[0]) for v in value))
    if shape == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if shape == "string":
        return isinstance(value, str)
    if shape == "boolean":
        return isinstance(value, bool)
    return True


def _parse_json(text: str) -> Any:
    """JSON from the model's text, tolerating markdown fences or prose around a single object."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


# ---- CLI call ----------------------------------------------------------------------------------------------------

async def _claude(prompt: str, model: str, timeout_s: float, system: str = _SYSTEM) -> tuple[str, Tokens]:
    """One `claude -p` call: no tools, no MCP, no settings/hooks, no saved session. Returns (text, tokens)."""
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", "--output-format", "json", "--model", model, "--tools", "",
        "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--system-prompt", system,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        cwd=tempfile.gettempdir(),  # keep the project's CLAUDE.md / settings out of the subagent
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout_s)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise ClaudeError(f"claude -p no respondió en {timeout_s:.0f}s") from None
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise ClaudeError(f"claude -p salió con código {proc.returncode}: {(err or out).decode()[:300]}") from None
    if data.get("is_error") or proc.returncode != 0:
        raise ClaudeError(f"claude -p falló: {str(data.get('result') or data.get('subtype'))[:300]}")
    text = data.get("result") or ""
    usage = data.get("usage") or {}
    if "input_tokens" in usage:
        tokens = Tokens(input=usage["input_tokens"] + usage.get("cache_creation_input_tokens", 0)
                        + usage.get("cache_read_input_tokens", 0), output=usage.get("output_tokens", 0))
    else:
        tokens = Tokens(input=estimate_tokens(prompt), output=estimate_tokens(text))
    return text, tokens


async def _ask_json(prompt: str, valid: Callable[[Any], bool], reminder: str, model: str,
                    timeout_s: float) -> tuple[Any, Tokens, float]:
    """Ask for JSON; on unparseable/invalid output retry once with a format reminder. Returns (value, tokens, ms)."""
    t0 = time.perf_counter()
    total = Tokens()
    text = ""
    for attempt in range(2):
        text, tokens = await _claude(prompt if attempt == 0 else
                                     f"{prompt}\n\nYour previous answer was not valid:\n{text[:500]}\n\n{reminder}",
                                     model, timeout_s)
        total = Tokens(input=total.input + tokens.input, output=total.output + tokens.output)
        try:
            value = _parse_json(text)
        except json.JSONDecodeError:
            continue
        if valid(value):
            return value, total, (time.perf_counter() - t0) * 1000
    raise ClaudeError(f"la respuesta de Claude no tiene el formato JSON pedido tras 2 intentos: {text[:300]!r}")


# ---- LLM adapter -------------------------------------------------------------------------------------------------

class ClaudeCLILLM:
    """`LLM` adapter backed by `claude -p`. `mock` is used only for its shape (see module docstring)."""

    def __init__(self, model: str = DEFAULT_MODEL, timeout_s: float = DEFAULT_TIMEOUT_S):
        self.model, self.timeout_s = model, timeout_s

    async def complete(self, agent: str, prompt: str, context: list[str],
                       mock: Callable[[], Any] | None) -> LLMResult:
        shape = _shape(mock()) if mock is not None else None
        parts = [f"You are the agent '{agent}'.", f"Task: {prompt}"]
        if context:
            parts.append("Context:\n" + "\n".join(f"- {c}" for c in context))
        fmt = ("Answer with a JSON value with exactly this structure (keys and nesting as shown; each leaf says the type "
               f"of the value you must compute from the task; numbers keep the units the task uses, e.g. '120 M EUR' is 120): "
               f"{json.dumps(shape)}" if shape is not None
               else "Answer with a JSON object.")
        parts.append(fmt)
        value, tokens, ms = await _ask_json(
            "\n\n".join(parts), lambda v: shape is None or _conforms(v, shape),
            f"Reply ONLY with the JSON. {fmt}", self.model, self.timeout_s)
        return LLMResult(output=value, tokens=tokens, latency_ms=ms)


# ---- autoheal corrector ------------------------------------------------------------------------------------------

def _describe(e: Event) -> dict[str, Any]:
    d: dict[str, Any] = {"id": e.id, "key": e.key, "agent": e.agent_id, "type": e.type.value, "summary": e.summary}
    if e.tool:
        d["tool"] = e.tool.name
    d["input"], d["output"] = e.input, e.output
    return d


class ClaudeCorrector:
    """`Corrector` (app/healing.py) that asks Claude for the root's corrected output, deduced from the evidence."""

    def __init__(self, model: str = DEFAULT_MODEL, timeout_s: float = DEFAULT_TIMEOUT_S):
        self.model, self.timeout_s = model, timeout_s
        self.last_latency_ms: float | None = None

    async def correct(self, root: Event, detection: Event, events: list[Event]) -> tuple[Any, str] | None:
        by_id = {e.id: e for e in events}
        err = detection.error
        evidence = {
            "detected_by": _describe(detection),
            "error": err.model_dump() if err else None,
            # What the evaluator consulted: its inputs are its independent evidence (e.g. a reference value).
            "events_the_evaluator_consulted": [_describe(by_id[p]) for p in detection.parents if p in by_id],
        }
        shape = _shape(root.output)
        prompt = "\n\n".join([
            "A multi-agent pipeline produced a wrong result. A reviewer detected it and the analysis points to the "
            "ROOT event below as the source of the error. Propose the corrected output of the ROOT event.",
            "ROOT event:\n" + json.dumps(_describe(root), ensure_ascii=False, default=str),
            "Parents of the ROOT event:\n" + json.dumps([_describe(by_id[p]) for p in root.parents if p in by_id],
                                                        ensure_ascii=False, default=str),
            "Evidence from the detection:\n" + json.dumps(evidence, ensure_ascii=False, default=str),
            "Rules: deduce the correction ONLY from the evidence (e.g. a reference value the reviewer fetched); never "
            "invent numbers. Keep exactly the same structure, keys and non-wrong values as the ROOT output; change only "
            "what the evidence shows is wrong. If the evidence is not enough, answer {\"corrected_output\": null, "
            "\"explicacion\": \"<por qué>\"}.",
            'Answer: {"corrected_output": <same shape as ROOT output: ' + json.dumps(shape) + '>, '
            '"explicacion": "<una línea en español: qué se corrige y en base a qué evidencia>"}',
        ])

        def valid(v: Any) -> bool:
            return (isinstance(v, dict) and isinstance(v.get("explicacion"), str)
                    and (v.get("corrected_output") is None or _conforms(v["corrected_output"], shape)))

        try:
            value, _, self.last_latency_ms = await _ask_json(
                prompt, valid, 'Reply ONLY with {"corrected_output": ..., "explicacion": "..."}.',
                self.model, self.timeout_s)
        except ClaudeError as e:
            # The autoheal loop treats None as "no proposal" and moves on to the next candidate.
            log.warning("ClaudeCorrector: %s", e)
            return None
        if value["corrected_output"] is None:
            return None
        return value["corrected_output"], value["explicacion"]
