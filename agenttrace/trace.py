"""Trace loading and validation.

AgentTrace analyses an *exported* agent trace offline. It does not
instrument, run, or call the agent. A trace is JSON:

    {
      "run_id": "run-123",
      "agent": "research-agent",
      "budget_tokens": 60000,          // optional
      "budget_usd": 2.00,              // optional
      "steps": [
        {"id": "s1", "type": "plan", "name": "plan_task",
         "started_ms": 0, "duration_ms": 420,
         "tokens_in": 900, "tokens_out": 220, "cost_usd": 0.004,
         "status": "ok", "args": "", "parent_id": null, "error": null},
        {"id": "s2", "type": "tool", "name": "search_web",
         "started_ms": 430, "duration_ms": 1800,
         "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
         "status": "ok", "args": "query='agent observability'",
         "parent_id": "s1", "error": null}
      ]
    }

Step types are ``llm``, ``tool`` and ``plan``. ``started_ms`` is an
offset from run start. Cost is whatever the trace says it is: AgentTrace
never invents prices.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

STEP_TYPES = ("llm", "tool", "plan")
STATUSES = ("ok", "error")


@dataclass
class Step:
    id: str
    type: str
    name: str
    started_ms: float
    duration_ms: float
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    status: str = "ok"
    args: str = ""
    parent_id: str | None = None
    error: str | None = None

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    @property
    def ended_ms(self) -> float:
        return self.started_ms + self.duration_ms

    @property
    def is_error(self) -> bool:
        return self.status == "error"


@dataclass
class Trace:
    run_id: str
    agent: str
    steps: list[Step]
    budget_tokens: int | None = None
    budget_usd: float | None = None
    synthetic: bool = False
    meta: dict = field(default_factory=dict)

    @property
    def wall_ms(self) -> float:
        return max((s.ended_ms for s in self.steps), default=0.0)

    @property
    def total_tokens(self) -> int:
        return sum(s.tokens for s in self.steps)

    @property
    def total_cost_usd(self) -> float:
        return round(sum(s.cost_usd for s in self.steps), 6)


def _step(raw: dict, index: int) -> Step:
    if not isinstance(raw, dict):
        raise ValueError(f"step {index}: expected an object, got {type(raw).__name__}")
    for key in ("id", "type", "name", "started_ms", "duration_ms"):
        if key not in raw:
            raise ValueError(f"step {index}: missing required field {key!r}")
    if raw["type"] not in STEP_TYPES:
        raise ValueError(
            f"step {raw['id']}: type must be one of {STEP_TYPES}, got {raw['type']!r}")
    status = raw.get("status", "ok")
    if status not in STATUSES:
        raise ValueError(f"step {raw['id']}: status must be one of {STATUSES}")
    if float(raw["duration_ms"]) < 0 or float(raw["started_ms"]) < 0:
        raise ValueError(f"step {raw['id']}: started_ms/duration_ms must be >= 0")
    return Step(
        id=str(raw["id"]), type=raw["type"], name=str(raw["name"]),
        started_ms=float(raw["started_ms"]), duration_ms=float(raw["duration_ms"]),
        tokens_in=int(raw.get("tokens_in", 0)), tokens_out=int(raw.get("tokens_out", 0)),
        cost_usd=float(raw.get("cost_usd", 0.0)), status=status,
        args=str(raw.get("args", "") or ""), parent_id=raw.get("parent_id"),
        error=raw.get("error"))


def parse_trace(data: dict) -> Trace:
    """Validate a decoded-JSON trace dict and return a Trace."""
    if not isinstance(data, dict) or "steps" not in data:
        raise ValueError("trace must be a JSON object with a 'steps' list")
    steps = [_step(s, i) for i, s in enumerate(data["steps"])]
    if not steps:
        raise ValueError("trace has no steps")
    ids = [s.id for s in steps]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate step ids in trace")
    known = set(ids)
    for s in steps:
        if s.parent_id is not None and s.parent_id not in known:
            raise ValueError(f"step {s.id}: parent_id {s.parent_id!r} not in trace")
        if s.parent_id == s.id:
            raise ValueError(f"step {s.id}: a step cannot be its own parent")
    steps.sort(key=lambda s: (s.started_ms, s.id))
    return Trace(
        run_id=str(data.get("run_id", "unnamed-run")),
        agent=str(data.get("agent", "unnamed-agent")),
        steps=steps,
        budget_tokens=data.get("budget_tokens"),
        budget_usd=data.get("budget_usd"),
        synthetic=bool(data.get("synthetic", False)),
        meta={k: v for k, v in data.items()
              if k not in ("steps", "run_id", "agent", "budget_tokens",
                           "budget_usd", "synthetic")})


def load_trace(path: str | Path) -> Trace:
    with open(path, encoding="utf-8") as fh:
        return parse_trace(json.load(fh))
