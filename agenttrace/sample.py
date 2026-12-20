"""Seeded synthetic sample traces — original, generated, labelled synthetic.

Two designed runs of a fictional research agent:
- ``healthy``: plans, searches distinct queries, fetches, summarises.
  No loops, no errors, inside budget. Expected verdict: READY.
- ``pathological``: the same search repeated in a loop, a retry storm
  against a failing API (timeouts + rate limits), a parse error, and a
  token budget blown part-way through. Expected verdict: NEEDS FIXES.

No real agent, user, or API was recorded; numbers are seeded so every
report in outputs/ reproduces exactly.
"""
from __future__ import annotations

import random


def _step(i, type_, name, started, duration, tin=0, tout=0, cost=0.0,
          status="ok", args="", parent=None, error=None):
    return {"id": f"s{i}", "type": type_, "name": name,
            "started_ms": round(started), "duration_ms": round(duration),
            "tokens_in": tin, "tokens_out": tout,
            "cost_usd": round(cost, 6), "status": status, "args": args,
            "parent_id": parent, "error": error}


def healthy_trace() -> dict:
    rng = random.Random(20261220)
    steps, t = [], 0.0

    def add(type_, name, dur, **kw):
        nonlocal t
        steps.append(_step(len(steps) + 1, type_, name, t, dur, **kw))
        t += dur + rng.uniform(40, 160)
        return steps[-1]["id"]

    plan = add("plan", "plan_task", 480, tin=1100, tout=260, cost=0.0051)
    queries = ["agent observability best practices",
               "llm tracing open telemetry",
               "agent loop detection techniques"]
    for q in queries:
        add("llm", "gpt-reasoner", rng.uniform(900, 1400),
            tin=rng.randint(1400, 2100), tout=rng.randint(180, 320),
            cost=rng.uniform(0.008, 0.013), parent=plan)
        add("tool", "search_web", rng.uniform(700, 1300),
            args=f"query='{q}'", parent=plan)
        add("tool", "fetch_page", rng.uniform(500, 1100),
            args=f"url='https://example.org/{q.split()[0]}'", parent=plan)
    add("llm", "gpt-reasoner", 2100, tin=5200, tout=940, cost=0.0245,
        parent=plan)
    add("tool", "save_report", 320, args="path='report.md'", parent=plan)
    add("llm", "gpt-reasoner", 800, tin=1600, tout=210, cost=0.0072,
        parent=plan)
    return {"run_id": "synthetic-healthy-001", "agent": "research-agent",
            "synthetic": True, "budget_tokens": 60000, "budget_usd": 1.00,
            "note": "Seeded synthetic trace; no real agent was recorded.",
            "steps": steps}


def pathological_trace() -> dict:
    rng = random.Random(20261221)
    steps, t = [], 0.0

    def add(type_, name, dur, **kw):
        nonlocal t
        steps.append(_step(len(steps) + 1, type_, name, t, dur, **kw))
        t += dur + rng.uniform(30, 120)
        return steps[-1]["id"]

    plan = add("plan", "plan_task", 520, tin=1300, tout=340, cost=0.0062)
    # Loop: the planner keeps re-issuing the identical search, and each
    # time the full (growing) context is re-sent to the LLM.
    for i in range(6):
        add("llm", "gpt-reasoner", rng.uniform(1500, 2600),
            tin=3000 + i * 2600, tout=rng.randint(300, 520),
            cost=0.016 + i * 0.011, parent=plan)
        add("tool", "search_web", rng.uniform(900, 1700),
            args="query='agent observability best practices'", parent=plan)
    # Retry storm: a flaky API, retried with no backoff.
    errors = ["Request timed out after 10000 ms",
              "429 Too Many Requests: rate limit exceeded",
              "Request timed out after 10000 ms",
              "429 Too Many Requests: rate limit exceeded",
              "Gateway timeout (504) from upstream",
              "429 Too Many Requests: rate limit exceeded"]
    for err in errors:
        add("tool", "crm_api", rng.uniform(2400, 4200), status="error",
            args="endpoint='/v2/customers?limit=500'", parent=plan,
            error=err)
    add("llm", "gpt-reasoner", 3200, tin=19800, tout=610, cost=0.0820,
        parent=plan)
    add("tool", "parse_json", 140, status="error",
        args="source='crm_api response'", parent=plan,
        error="JSONDecodeError: Expecting value at line 1 column 1")
    add("llm", "gpt-reasoner", 2900, tin=21400, tout=540, cost=0.0890,
        parent=plan)
    add("tool", "fetch_page", 9600, args="url='https://example.org/slow'",
        parent=plan)
    add("llm", "gpt-reasoner", 2400, tin=22800, tout=480, cost=0.0940,
        parent=plan)
    return {"run_id": "synthetic-pathological-001",
            "agent": "research-agent", "synthetic": True,
            "budget_tokens": 60000, "budget_usd": 0.25,
            "note": "Seeded synthetic trace with a designed loop, retry "
                    "storm, parse error and budget overrun; no real agent "
                    "was recorded.",
            "steps": steps}


def generate_samples() -> dict[str, dict]:
    return {"healthy": healthy_trace(),
            "pathological": pathological_trace()}
