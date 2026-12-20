"""JSON and Markdown rendering of an analysis Report."""
from __future__ import annotations

import json

from .analysis import Report


def render_json(report: Report) -> str:
    return json.dumps(report.to_dict(), indent=2) + "\n"


def _table(rows: list[list[str]]) -> str:
    head = "| " + " | ".join(rows[0]) + " |"
    sep = "|" + "|".join("---" for _ in rows[0]) + "|"
    body = ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join([head, sep] + body)


def render_markdown(report: Report) -> str:
    t, b = report.trace, report.budget
    lines = [
        f"# AgentTrace report — {t.run_id}",
        "",
        f"- **Agent:** {t.agent}"
        + ("  ·  **synthetic sample trace**" if t.synthetic else ""),
        f"- **Verdict:** {report.verdict}  ·  "
        f"**Health score:** {report.health_score}/100",
        f"- **Steps:** {len(t.steps)}  ·  **Wall time:** "
        f"{t.wall_ms / 1000:.1f} s  ·  **Tokens:** {t.total_tokens:,}  ·  "
        f"**Cost (trace-supplied):** ${t.total_cost_usd:.4f}",
        f"- **Errors:** {report.errors['total']} "
        f"({report.errors['rate']:.0%}) "
        f"{report.errors['by_class'] or ''}",
        "",
        "## Findings",
        "",
    ]
    if report.findings:
        for f in report.findings:
            lines += [f"### [{f.severity.upper()}] {f.kind}",
                      "", f.message, "", f"**Fix:** {f.fix}", ""]
    else:
        lines += ["No findings. No loops, retry storms, budget overruns or "
                  "latency/cost hotspots detected.", ""]
    if report.deductions:
        lines += ["## Health-score deductions", "",
                  _table([["Kind", "Points deducted"]]
                         + [[d["kind"], str(d["points"])]
                            for d in report.deductions]), ""]
    lines += ["## Cost & latency by step type", "",
              _table([["Type", "Steps", "Errors", "Total ms", "p50 ms",
                       "p95 ms", "Tokens", "Cost $"]]
                     + [[name, str(v["count"]), str(v["errors"]),
                         f"{v['duration_ms_total']:,.0f}",
                         f"{v['duration_ms_p50']:,.0f}",
                         f"{v['duration_ms_p95']:,.0f}",
                         f"{v['tokens']:,}", f"{v['cost_usd']:.4f}"]
                        for name, v in report.by_type.items()]), ""]
    if report.by_tool:
        lines += ["## Cost & latency by tool", "",
                  _table([["Tool", "Calls", "Errors", "Total ms", "p95 ms",
                           "Cost $"]]
                         + [[name, str(v["count"]), str(v["errors"]),
                             f"{v['duration_ms_total']:,.0f}",
                             f"{v['duration_ms_p95']:,.0f}",
                             f"{v['cost_usd']:.4f}"]
                            for name, v in report.by_tool.items()]), ""]
    lines += ["## Budget", ""]
    if b["budget_tokens"]:
        lines.append(
            f"- Token budget: {b['total_tokens']:,} / "
            f"{b['budget_tokens']:,} ({b.get('budget_used_pct')}%), "
            f"burn rate {b['tokens_per_step']:,.0f} tokens/step, "
            f"projected cap crossing at step "
            f"#{b['projected_overrun_step']}"
            + (f", actually crossed at step #{b['overrun_index']} "
               f"({b['overrun_step_id']})" if b["overrun_step_id"]
               else ", never crossed") + ".")
    if b["budget_usd"]:
        lines.append(f"- USD budget: ${b['total_cost_usd']:.4f} / "
                     f"${b['budget_usd']:.2f}.")
    if not b["budget_tokens"] and not b["budget_usd"]:
        lines.append("- No budget cap supplied in the trace.")
    lines += ["", "## Critical path", "",
              f"{' -> '.join(report.critical['names'])} "
              f"({report.critical['duration_ms']:,.0f} ms of summed step "
              "duration along the longest parent chain).", "",
              "---",
              "*AgentTrace analyses exported traces offline; it does not "
              "instrument or run the agent, and cost uses trace-supplied "
              "prices.*", ""]
    return "\n".join(lines)
