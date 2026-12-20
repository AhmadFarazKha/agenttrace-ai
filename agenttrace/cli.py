"""Command-line interface: python -m agenttrace TRACE.json [options]."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analysis import analyse
from .report import render_json, render_markdown
from .sample import generate_samples
from .trace import load_trace, parse_trace


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="agenttrace",
        description="Debug an exported LLM-agent trace offline: loop and "
                    "retry-storm detection, cost/latency breakdown, token "
                    "budget burn-down, error classification, health score.")
    p.add_argument("trace", nargs="?",
                   help="path to a trace JSON file (see examples/)")
    p.add_argument("--sample", choices=("healthy", "pathological"),
                   help="analyse a bundled seeded synthetic sample instead")
    p.add_argument("--budget-tokens", type=int,
                   help="override the trace token budget cap")
    p.add_argument("--budget-usd", type=float,
                   help="override the trace USD budget cap")
    p.add_argument("--json", metavar="PATH", help="write JSON report here")
    p.add_argument("--md", metavar="PATH", help="write Markdown report here")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.sample:
        trace = parse_trace(generate_samples()[args.sample])
    elif args.trace:
        try:
            trace = load_trace(args.trace)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"error: cannot load trace: {exc}", file=sys.stderr)
            return 2
    else:
        build_parser().print_usage(sys.stderr)
        print("error: give a trace path or --sample", file=sys.stderr)
        return 2
    if args.budget_tokens is not None:
        trace.budget_tokens = args.budget_tokens
    if args.budget_usd is not None:
        trace.budget_usd = args.budget_usd

    report = analyse(trace)
    t = trace
    print(f"AgentTrace — {t.run_id} ({t.agent})"
          + (" [synthetic sample]" if t.synthetic else ""))
    print(f"  steps {len(t.steps)} · wall {t.wall_ms / 1000:.1f}s · "
          f"tokens {t.total_tokens:,} · cost ${t.total_cost_usd:.4f} · "
          f"errors {report.errors['total']} {report.errors['by_class']}")
    print(f"  health {report.health_score}/100 · verdict {report.verdict}")
    for f in report.findings:
        print(f"  [{f.severity.upper()}] {f.kind}: {f.message}")
        print(f"      fix: {f.fix}")
    if not report.findings:
        print("  no findings: no loops, retry storms or budget overruns")
    b = report.budget
    if b["budget_tokens"]:
        print(f"  budget {b['total_tokens']:,}/{b['budget_tokens']:,} tokens "
              f"({b.get('budget_used_pct')}%), burn "
              f"{b['tokens_per_step']:,.0f}/step, projected crossing at "
              f"step #{b['projected_overrun_step']}")
    print(f"  critical path {' -> '.join(report.critical['names'])} "
          f"({report.critical['duration_ms']:,.0f} ms)")
    if args.json:
        Path(args.json).write_text(render_json(report), encoding="utf-8")
        print(f"  wrote {args.json}")
    if args.md:
        Path(args.md).write_text(render_markdown(report), encoding="utf-8")
        print(f"  wrote {args.md}")
    return 0 if report.verdict == "READY" else 1


if __name__ == "__main__":
    raise SystemExit(main())
