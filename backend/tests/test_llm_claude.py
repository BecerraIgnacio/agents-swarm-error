"""Real `claude -p` calls: slow and billed, so they run only with RUN_REAL_LLM=1.

    RUN_REAL_LLM=1 uv run pytest tests/test_llm_claude.py -s
"""

import asyncio
import os
import time

import pytest

from app.analysis import analyze
from app.llm_claude import ClaudeCLILLM, ClaudeCorrector, _conforms, _shape
from app.runtime import Runtime
from app.scenarios import demo

real = pytest.mark.skipif(os.environ.get("RUN_REAL_LLM") != "1", reason="set RUN_REAL_LLM=1 to call the real claude CLI")


def test_shape_hides_values_and_checks_keys():
    mock = {"revenue_eur": 120.0, "rate": 0.92, "sections": ["secret"], "ok": True}
    shape = _shape(mock)
    assert shape == {"revenue_eur": "number", "rate": "number", "sections": ["string"], "ok": "boolean"}
    assert "0.92" not in str(shape) and "secret" not in str(shape)
    assert _conforms({"revenue_eur": 1, "rate": 2.5, "sections": [], "ok": False, "extra": 1}, shape)
    assert not _conforms({"revenue_eur": 1, "rate": "x", "sections": [], "ok": False}, shape)


def _fx_failure():
    rt = Runtime("r")
    asyncio.run(demo.run(rt))
    analysis = analyze(rt.events)
    by_id = {e.id: e for e in rt.events}
    return rt.events, by_id[analysis.root_causes[0].event_id], by_id[analysis.detections[0]]


@real
def test_cli_llm_returns_expected_keys():
    r = asyncio.run(ClaudeCLILLM().complete(
        "analyst", "Convert 120 M EUR to USD using rate 1.08 EUR/USD.", [],
        mock=lambda: {"revenue_eur": 0.0, "rate": 0.0, "revenue_usd": 0.0}))
    print(f"\nClaudeCLILLM -> {r.output} ({r.latency_ms:.0f} ms, {r.tokens})")
    assert set(r.output) >= {"revenue_eur", "rate", "revenue_usd"}
    assert abs(r.output["revenue_usd"] - 129.6) < 0.01


@real
def test_corrector_proposes_reference_rate():
    events, root, detection = _fx_failure()
    assert root.key == "researcher:fx"
    out = asyncio.run(ClaudeCorrector().correct(root, detection, events))
    print(f"\nClaudeCorrector -> {out}")
    assert out is not None
    fixed, why = out
    assert fixed["rate"] == 1.08 and set(fixed) == set(root.output)
    assert why


@real
def test_demo_end_to_end_with_claude():
    rt = Runtime("r", llm=ClaudeCLILLM())
    t0 = time.perf_counter()
    final = asyncio.run(demo.run(rt))
    analysis = analyze(rt.events)
    by_id = {e.id: e for e in rt.events}
    root = by_id[analysis.root_causes[0].event_id] if analysis.root_causes else None
    print(f"\ndemo con Claude: {time.perf_counter() - t0:.1f}s, review={final['review']}, "
          f"raíz={root.key if root else None}, report.revenue_usd={final['report'].get('revenue_usd')}")
    assert final["review"] == "fail"
    assert root is not None and root.key == "researcher:fx"
