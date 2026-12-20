"""Agent run analysis: loops, cost/latency, budget, errors, retries,
critical path and a documented health score.

Every finding carries a concrete fix suggestion. All thresholds live in
CONFIG so they can be read, tested and tuned; the same trace always
produces the same report (no model, no randomness).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .trace import Step, Trace

CONFIG = {
    "loop_min_repeats": 3,        # same tool+args this many times = loop
    "cycle_min_repeats": 3,       # repeated tool-name cycle this many times
    "retry_storm_min": 4,         # errors on one tool inside the window
    "retry_window_ms": 30_000,    # storm window
    "p95_latency_warn_ms": 8_000,  # step p95 above this costs health points
    "cost_concentration": 0.60,   # one tool >60% of cost is flagged
}

# Health-score deductions (documented, capped per category). Start at 100.
DEDUCTIONS = {
    "loop": 25,            # per distinct loop, category cap 40
    "cycle": 15,           # per repeated tool cycle, cap 30
    "retry_storm": 20,     # per storming tool, cap 30
    "budget_overrun": 20,  # token or USD budget exceeded
    "error_rate": 20,      # scaled: error_rate * 20, so 50% errors = -10
    "latency_p95": 10,     # p95 step latency over threshold
    "cost_concentration": 5,
}
CATEGORY_CAPS = {"loop": 40, "cycle": 30, "retry_storm": 30}

ERROR_PATTERNS = [
    ("rate_limit", r"rate.?limit|429|too many requests|quota"),
    ("timeout", r"time.?out|timed out|deadline exceeded|504"),
    ("parse_error", r"parse|invalid json|jsondecode|schema|validation|malformed"),
    ("tool_error", r"tool|api error|500|502|503|connection|not found|404|permission|403"),
]


def classify_error(message: str | None) -> str:
    """Classify an error message into a small, actionable taxonomy."""
    if not message:
        return "unknown"
    text = message.lower()
    for label, pattern in ERROR_PATTERNS:
        if re.search(pattern, text):
            return label
    return "unknown"


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolation percentile (p in 0..100). Empty -> 0.0."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (p / 100.0) * (len(ordered) - 1)
    lo, hi = math.floor(rank), math.ceil(rank)
    if lo == hi:
        return float(ordered[int(rank)])
    frac = rank - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def _norm_args(args: str) -> str:
    return re.sub(r"\s+", " ", args.strip().lower())


@dataclass
class Finding:
    kind: str
    severity: str            # critical | warning
    message: str
    fix: str
    step_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity,
                "message": self.message, "fix": self.fix,
                "step_ids": self.step_ids}


def detect_loops(trace: Trace) -> list[Finding]:
    """Same tool called with the same arguments >= loop_min_repeats times."""
    groups: dict[tuple[str, str], list[Step]] = defaultdict(list)
    for s in trace.steps:
        if s.type == "tool":
            groups[(s.name, _norm_args(s.args))].append(s)
    findings = []
    for (name, args), steps in sorted(groups.items()):
        if len(steps) >= CONFIG["loop_min_repeats"]:
            wasted_ms = sum(s.duration_ms for s in steps[1:])
            wasted_cost = sum(s.cost_usd for s in steps[1:])
            findings.append(Finding(
                kind="loop", severity="critical",
                message=(f"Tool '{name}' called {len(steps)}x with identical "
                         f"arguments ({args or 'no args'}); repeats wasted "
                         f"{wasted_ms:,.0f} ms and ${wasted_cost:.4f}."),
                fix=(f"Memoise '{name}' results per argument set, or add a "
                     "no-progress guard: if the same tool+args repeats, force "
                     "the planner to change strategy or stop."),
                step_ids=[s.id for s in steps]))
    return findings


def detect_cycles(trace: Trace) -> list[Finding]:
    """Repeated tool cycles with identical arguments, e.g.
    search(q) -> fetch(u) -> search(q) -> fetch(u) -> ...

    Argument identity matters: search -> fetch with *different* queries
    is normal research behaviour, not circling, and must not flag.
    """
    sigs = [(s.name, _norm_args(s.args))
            for s in trace.steps if s.type == "tool"]
    findings, seen = [], set()
    for size in (2, 3):
        counts = Counter(tuple(sigs[i:i + size])
                         for i in range(len(sigs) - size + 1))
        for cycle, count in sorted(counts.items()):
            names = tuple(name for name, _ in cycle)
            if count >= CONFIG["cycle_min_repeats"] \
                    and len(set(names)) > 1 and cycle not in seen:
                # A pure repeat of one tool is a loop, not a cycle.
                seen.add(cycle)
                findings.append(Finding(
                    kind="cycle", severity="warning",
                    message=(f"Tool cycle {' -> '.join(names)} with "
                             f"identical arguments repeated {count}x; "
                             "the agent is circling without converging."),
                    fix=("Add a visited-state check or a max-iterations cap "
                         "per sub-goal, and feed the cycle history back to "
                         "the planner so it can break out."),
                    step_ids=[]))
    return findings


def detect_retry_storms(trace: Trace) -> list[Finding]:
    """Many errors on one tool inside a short window = retry storm."""
    findings = []
    by_tool: dict[str, list[Step]] = defaultdict(list)
    for s in trace.steps:
        if s.type == "tool" and s.is_error:
            by_tool[s.name].append(s)
    for name, errors in sorted(by_tool.items()):
        errors.sort(key=lambda s: s.started_ms)
        worst = 0
        for i, first in enumerate(errors):
            in_window = [e for e in errors[i:]
                          if e.started_ms - first.started_ms
                          <= CONFIG["retry_window_ms"]]
            worst = max(worst, len(in_window))
        if worst >= CONFIG["retry_storm_min"]:
            kinds = Counter(classify_error(e.error) for e in errors)
            findings.append(Finding(
                kind="retry_storm", severity="critical",
                message=(f"Tool '{name}' failed {len(errors)}x "
                         f"({worst} within {CONFIG['retry_window_ms'] // 1000}s; "
                         f"classes: {dict(kinds)}). Retries are burning "
                         "latency and budget without backoff."),
                fix=(f"Cap retries on '{name}' (e.g. 3) with exponential "
                     "backoff + jitter, add a circuit breaker, and surface "
                     "the failure to the planner instead of retrying blind."),
                step_ids=[e.id for e in errors]))
    return findings


def breakdown(steps: list[Step], key) -> dict:
    """Cost/latency/token breakdown grouped by `key(step)`."""
    groups: dict[str, list[Step]] = defaultdict(list)
    for s in steps:
        groups[key(s)].append(s)
    out = {}
    for name, group in sorted(groups.items()):
        durations = [s.duration_ms for s in group]
        out[name] = {
            "count": len(group),
            "errors": sum(1 for s in group if s.is_error),
            "duration_ms_total": round(sum(durations), 1),
            "duration_ms_mean": round(sum(durations) / len(durations), 1),
            "duration_ms_p50": round(percentile(durations, 50), 1),
            "duration_ms_p95": round(percentile(durations, 95), 1),
            "duration_ms_max": round(max(durations), 1),
            "tokens": sum(s.tokens for s in group),
            "cost_usd": round(sum(s.cost_usd for s in group), 6),
        }
    return out


def budget_analysis(trace: Trace) -> dict:
    """Token burn-down vs cap, first overrun step, projected overrun."""
    cumulative, series = 0, []
    for s in trace.steps:
        cumulative += s.tokens
        series.append({"step_id": s.id, "cumulative_tokens": cumulative,
                       "cumulative_cost_usd": round(
                           sum(x.cost_usd for x in trace.steps
                               [:trace.steps.index(s) + 1]), 6)})
    result = {"budget_tokens": trace.budget_tokens,
              "budget_usd": trace.budget_usd,
              "total_tokens": trace.total_tokens,
              "total_cost_usd": trace.total_cost_usd,
              "series": series,
              "overrun_step_id": None, "overrun_index": None,
              "projected_overrun_step": None, "tokens_per_step": None}
    n = len(trace.steps)
    if n:
        result["tokens_per_step"] = round(trace.total_tokens / n, 1)
    if trace.budget_tokens:
        for i, point in enumerate(series):
            if point["cumulative_tokens"] > trace.budget_tokens:
                result["overrun_step_id"] = point["step_id"]
                result["overrun_index"] = i + 1  # 1-based step number
                break
        # Linear projection from the observed burn rate: at which step
        # would the cap be crossed if the run kept burning at this rate?
        rate = trace.total_tokens / n if n else 0
        if rate > 0:
            result["projected_overrun_step"] = math.ceil(
                trace.budget_tokens / rate)
    result["token_budget_exceeded"] = bool(
        trace.budget_tokens and trace.total_tokens > trace.budget_tokens)
    result["usd_budget_exceeded"] = bool(
        trace.budget_usd and trace.total_cost_usd > trace.budget_usd)
    if trace.budget_tokens:
        result["budget_used_pct"] = round(
            100.0 * trace.total_tokens / trace.budget_tokens, 1)
    return result


def critical_path(trace: Trace) -> dict:
    """Longest parent-chain by summed duration (the latency backbone)."""
    by_id = {s.id: s for s in trace.steps}
    memo: dict[str, tuple[float, list[str]]] = {}

    def best(step: Step, seen: frozenset) -> tuple[float, list[str]]:
        if step.id in memo:
            return memo[step.id]
        if step.parent_id and step.parent_id in by_id \
                and step.parent_id not in seen:
            parent_ms, parent_path = best(by_id[step.parent_id],
                                          seen | {step.id})
            result = (parent_ms + step.duration_ms, parent_path + [step.id])
        else:
            result = (step.duration_ms, [step.id])
        memo[step.id] = result
        return result

    total, path = max((best(s, frozenset()) for s in trace.steps),
                      key=lambda t: t[0])
    return {"step_ids": path, "duration_ms": round(total, 1),
            "names": [by_id[i].name for i in path]}


@dataclass
class Report:
    trace: Trace
    findings: list[Finding]
    by_type: dict
    by_tool: dict
    budget: dict
    errors: dict
    critical: dict
    health_score: float
    deductions: list[dict]
    verdict: str

    def to_dict(self) -> dict:
        t = self.trace
        return {
            "run_id": t.run_id, "agent": t.agent, "synthetic": t.synthetic,
            "steps": len(t.steps), "wall_ms": round(t.wall_ms, 1),
            "total_tokens": t.total_tokens,
            "total_cost_usd": t.total_cost_usd,
            "health_score": self.health_score, "verdict": self.verdict,
            "deductions": self.deductions,
            "findings": [f.to_dict() for f in self.findings],
            "by_type": self.by_type, "by_tool": self.by_tool,
            "budget": self.budget, "errors": self.errors,
            "critical_path": self.critical,
        }


def analyse(trace: Trace) -> Report:
    findings = (detect_loops(trace) + detect_cycles(trace)
                + detect_retry_storms(trace))
    by_type = breakdown(trace.steps, lambda s: s.type)
    by_tool = breakdown([s for s in trace.steps if s.type == "tool"],
                        lambda s: s.name)
    budget = budget_analysis(trace)

    error_steps = [s for s in trace.steps if s.is_error]
    error_classes = Counter(classify_error(s.error) for s in error_steps)
    errors = {"total": len(error_steps),
              "rate": round(len(error_steps) / len(trace.steps), 4),
              "by_class": dict(sorted(error_classes.items())),
              "step_ids": [s.id for s in error_steps]}

    if budget["token_budget_exceeded"] or budget["usd_budget_exceeded"]:
        findings.append(Finding(
            kind="budget_overrun", severity="critical",
            message=(f"Budget exceeded: {trace.total_tokens:,} tokens"
                     + (f" vs cap {trace.budget_tokens:,}"
                        f" ({budget.get('budget_used_pct')}%)"
                        if trace.budget_tokens else "")
                     + (f", first crossed at step "
                        f"#{budget['overrun_index']} "
                        f"({budget['overrun_step_id']})"
                        if budget["overrun_step_id"] else "")
                     + f"; cost ${trace.total_cost_usd:.4f}"
                     + (f" vs cap ${trace.budget_usd:.2f}"
                        if trace.budget_usd else "") + "."),
            fix=("Enforce a hard token/cost budget in the agent loop with a "
                 "soft warning at 80%, summarise or truncate tool outputs "
                 "before they re-enter the context, and stop or degrade "
                 "gracefully at the cap instead of discovering it after."),
            step_ids=[budget["overrun_step_id"]]
            if budget["overrun_step_id"] else []))

    durations = [s.duration_ms for s in trace.steps]
    p95 = percentile(durations, 95)
    if p95 > CONFIG["p95_latency_warn_ms"]:
        findings.append(Finding(
            kind="latency_p95", severity="warning",
            message=(f"Step latency p95 is {p95:,.0f} ms "
                     f"(threshold {CONFIG['p95_latency_warn_ms']:,} ms); "
                     "a few slow steps dominate the run."),
            fix=("Add per-tool timeouts, cache slow tool results, and "
                 "parallelise independent tool calls instead of running "
                 "them sequentially."),
            step_ids=[s.id for s in trace.steps
                      if s.duration_ms >= p95][:5]))

    if by_tool and trace.total_cost_usd > 0:
        top_name, top = max(by_tool.items(), key=lambda kv: kv[1]["cost_usd"])
        share = top["cost_usd"] / trace.total_cost_usd
        if share > CONFIG["cost_concentration"]:
            findings.append(Finding(
                kind="cost_concentration", severity="warning",
                message=(f"'{top_name}' accounts for {share:.0%} of run "
                         f"cost (${top['cost_usd']:.4f} of "
                         f"${trace.total_cost_usd:.4f})."),
                fix=(f"Review '{top_name}' call count and payload size; "
                     "batch, cache, or route routine calls to a cheaper "
                     "model/tool tier."),
                step_ids=[]))

    # --- health score: documented deductions, capped per category ---
    deductions: list[dict] = []
    per_kind: Counter = Counter()
    for f in findings:
        if f.kind in DEDUCTIONS and f.kind != "error_rate":
            per_kind[f.kind] += DEDUCTIONS[f.kind]
    for kind, points in sorted(per_kind.items()):
        capped = min(points, CATEGORY_CAPS.get(kind, points))
        deductions.append({"kind": kind, "points": capped})
    error_points = round(errors["rate"] * DEDUCTIONS["error_rate"], 1)
    if error_points:
        deductions.append({"kind": "error_rate", "points": error_points})
    score = max(0.0, round(100.0 - sum(d["points"] for d in deductions), 1))
    has_critical = any(f.severity == "critical" for f in findings)
    verdict = "READY" if score >= 80 and not has_critical else "NEEDS FIXES"

    return Report(trace=trace, findings=findings, by_type=by_type,
                  by_tool=by_tool, budget=budget, errors=errors,
                  critical=critical_path(trace), health_score=score,
                  deductions=deductions, verdict=verdict)
