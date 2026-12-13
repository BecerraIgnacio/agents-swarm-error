"""Scenario registry. A scenario module exposes NAME, AGENTS, `async run(rt, **params)` and `known_good(key)`."""

from app.scenarios import demo

SCENARIOS = {demo.NAME: demo}
