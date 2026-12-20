#!/usr/bin/env python3
"""Regenerate the bundled demo: synthetic samples, reports, charts, CLI shot.

Sample data is synthetic and seeded (see agenttrace/sample.py), so every
number in outputs/measured.json reproduces exactly. Pillow is a
demo-only dependency; the agenttrace package itself is pure stdlib.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from agenttrace.analysis import analyse  # noqa: E402
from agenttrace.report import render_json, render_markdown  # noqa: E402
from agenttrace.sample import generate_samples  # noqa: E402
from agenttrace.trace import parse_trace  # noqa: E402

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
BG = (10, 15, 36)
PANEL = (16, 24, 52)
TEXT = (248, 250, 252)
MUTED = (148, 163, 184)
ACCENT = (56, 189, 248)       # sky
GOOD = (52, 211, 153)
WARN = (245, 158, 11)
BAD = (244, 63, 94)
TYPE_COLOURS = {"llm": ACCENT, "tool": GOOD, "plan": WARN}


def font(size: int, bold: bool = False, mono: bool = False):
    if mono:
        name = "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"
    else:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(FONT_DIR / name), size)


def timeline_chart(trace, report, path: Path) -> None:
    """Gantt-style step timeline; errors in red, loop repeats visible."""
    w, h = 1600, 980
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    d.text((60, 40), "AgentTrace AI — pathological run timeline",
           font=font(42, bold=True), fill=TEXT)
    d.text((60, 100),
           f"{len(trace.steps)} steps · health {report.health_score}/100 · "
           f"{report.verdict} · seeded synthetic trace",
           font=font(26), fill=MUTED)
    left, right, top = 330, 1540, 170
    row_h = min(30, (h - top - 90) // len(trace.steps))
    wall = trace.wall_ms or 1.0
    for i, s in enumerate(trace.steps):
        y = top + i * row_h
        d.text((60, y), f"{s.id} {s.name}"[:26], font=font(19, mono=True),
               fill=BAD if s.is_error else MUTED)
        x0 = left + (right - left) * s.started_ms / wall
        x1 = max(x0 + 4, left + (right - left) * s.ended_ms / wall)
        colour = BAD if s.is_error else TYPE_COLOURS[s.type]
        d.rounded_rectangle([x0, y + 2, x1, y + row_h - 6], 4, fill=colour)
    ly = h - 58
    for label, colour in (("llm", ACCENT), ("tool", GOOD), ("plan", WARN),
                          ("error", BAD)):
        d.rectangle([left, ly, left + 26, ly + 18], fill=colour)
        d.text((left + 36, ly - 2), label, font=font(22), fill=TEXT)
        left += 190
    d.text((right - 330, ly - 2), f"wall {wall / 1000:.1f} s",
           font=font(22), fill=MUTED)
    img.save(path)


def burndown_chart(reports: dict, path: Path) -> None:
    """Cumulative token burn vs the 60k budget cap, both sample runs."""
    w, h = 1600, 940
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    d.text((60, 40), "Token burn-down vs budget cap",
           font=font(42, bold=True), fill=TEXT)
    d.text((60, 100), "Cumulative tokens per step · cap 60,000 · "
           "seeded synthetic traces", font=font(26), fill=MUTED)
    left, right, top, bottom = 130, 1540, 190, 800
    d.rounded_rectangle([left, top, right, bottom], 14, fill=PANEL,
                        outline=(51, 65, 105), width=2)
    max_steps = max(len(r.budget["series"]) for r in reports.values())
    max_tokens = max(r.trace.total_tokens for r in reports.values()) * 1.08

    def xy(step_idx: int, tokens: float):
        return (left + (right - left) * step_idx / max(1, max_steps - 1),
                bottom - (bottom - top) * tokens / max_tokens)

    cap = 60000
    _, cap_y = xy(0, cap)
    for x in range(left, right, 26):  # dashed cap line
        d.line([x, cap_y, min(x + 14, right), cap_y], fill=BAD, width=3)
    d.text((right - 330, cap_y - 38), "budget cap 60,000",
           font=font(24, bold=True), fill=BAD)
    for label, report, colour in (
            ("pathological", reports["pathological"], BAD),
            ("healthy", reports["healthy"], GOOD)):
        points = [xy(i, p["cumulative_tokens"])
                  for i, p in enumerate(report.budget["series"])]
        d.line(points, fill=colour, width=5, joint="curve")
        for p in points:
            d.ellipse([p[0] - 5, p[1] - 5, p[0] + 5, p[1] + 5], fill=colour)
        d.text((points[-1][0] - 430, points[-1][1] - 14),
               f"{label}: {report.trace.total_tokens:,} tokens",
               font=font(26, bold=True), fill=colour)
    over = reports["pathological"].budget
    if over["overrun_index"]:
        idx = over["overrun_index"] - 1
        px, py = xy(idx, over["series"][idx]["cumulative_tokens"])
        d.ellipse([px - 13, py - 13, px + 13, py + 13], outline=WARN,
                  width=5)
        d.text((px + 22, py - 52),
               f"cap crossed at step #{over['overrun_index']}",
               font=font(24, bold=True), fill=WARN)
    d.text((left, bottom + 24), "step #", font=font(22), fill=MUTED)
    d.text((right - 560, bottom + 24),
           f"health healthy {reports['healthy'].health_score}/100 · "
           f"pathological {reports['pathological'].health_score}/100",
           font=font(22), fill=MUTED)
    img.save(path)


def cli_shot(path: Path) -> str:
    """Run the real CLI on the pathological sample and render its output."""
    proc = subprocess.run(
        [sys.executable, "-m", "agenttrace", "--sample", "pathological"],
        cwd=ROOT, capture_output=True, text=True)
    text = ("$ python -m agenttrace --sample pathological\n"
            + proc.stdout + f"[exit code {proc.returncode} — "
            "1 = NEEDS FIXES, CI-friendly]")
    lines = []
    for raw in text.splitlines():
        while len(raw) > 108:
            cut = raw.rfind(" ", 0, 108)
            lines.append(raw[:cut])
            raw = "      " + raw[cut + 1:]
        lines.append(raw)
    w, line_h = 1600, 30
    h = 70 + line_h * len(lines)
    img = Image.new("RGB", (w, h), (5, 8, 20))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([24, 24, w - 24, h - 24], 16, fill=PANEL,
                        outline=(51, 65, 105), width=2)
    for i, line in enumerate(lines):
        colour = TEXT
        if "[CRITICAL]" in line or "NEEDS FIXES" in line:
            colour = BAD
        elif line.startswith("$"):
            colour = ACCENT
        elif "fix:" in line:
            colour = GOOD
        d.text((52, 48 + i * line_h), line, font=font(21, mono=True),
               fill=colour)
    img.save(path)
    return text


def main() -> None:
    examples, outputs = ROOT / "examples", ROOT / "outputs"
    examples.mkdir(exist_ok=True)
    outputs.mkdir(exist_ok=True)
    samples = generate_samples()
    reports, measured = {}, {
        "sample": "seeded synthetic agent traces "
                  "(agenttrace/sample.py): one healthy run, one "
                  "pathological run with designed loop + retry storm + "
                  "budget overrun; no real agent was recorded"}
    start = time.perf_counter()
    for name, data in samples.items():
        (examples / f"{name}_trace.json").write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8")
        trace = parse_trace(data)
        report = analyse(trace)
        reports[name] = report
        (outputs / f"{name}_report.json").write_text(
            render_json(report), encoding="utf-8")
        (outputs / f"{name}_report.md").write_text(
            render_markdown(report), encoding="utf-8")
        measured[name] = {
            "steps": len(trace.steps),
            "wall_s": round(trace.wall_ms / 1000, 1),
            "total_tokens": trace.total_tokens,
            "total_cost_usd": trace.total_cost_usd,
            "budget_tokens": trace.budget_tokens,
            "budget_used_pct": report.budget.get("budget_used_pct"),
            "overrun_step": report.budget["overrun_index"],
            "errors": report.errors,
            "health_score": report.health_score,
            "verdict": report.verdict,
            "findings": [f"{f.severity}:{f.kind}"
                         for f in report.findings],
            "critical_path_ms": report.critical["duration_ms"],
            "by_type": report.by_type,
        }
    measured["analysis_runtime_ms_both_traces"] = round(
        (time.perf_counter() - start) * 1000, 1)
    measured["runtime_dependencies"] = 0
    (outputs / "measured.json").write_text(
        json.dumps(measured, indent=2) + "\n", encoding="utf-8")
    timeline_chart(reports["pathological"].trace,
                   reports["pathological"], outputs / "timeline_chart.png")
    burndown_chart(reports, outputs / "burndown_chart.png")
    cli_shot(outputs / "cli_output.png")
    print(json.dumps({k: measured[k] for k in
                      ("healthy", "pathological",
                       "analysis_runtime_ms_both_traces")},
                     indent=2)[:1600])
    print("demo regenerated in", outputs)


if __name__ == "__main__":
    main()
