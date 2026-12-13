"""Scenario registry. A scenario module exposes NAME, AGENTS, `async run(rt, **params)` and `known_good(key)`.

Optional narration for the UI (RunInfo): TITLE, DESCRIPTION, AGENT_ROLES {agent: role} and `injected_fault(**params)`
(or a constant) describing the fault the run carries, None when clean."""

from app.scenarios import demo

SCENARIOS = {demo.NAME: demo}
