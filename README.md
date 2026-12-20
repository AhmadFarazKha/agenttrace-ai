# AgentTrace AI

**LLM agent run debugger / observability utility** — pure Python standard library, zero runtime dependencies, Python 3.10+.

AgentTrace AI takes an exported agent trace (JSON steps: `llm` / `tool` / `plan`, with timing, tokens, cost, status, tool arguments and parent links) and answers the questions you actually ask after an agent run goes wrong: Did it loop? Did it retry-storm a failing API? Where did the tokens and dollars go? At which step did it blow the budget — and at which step *would* it have blown it, projected from the burn rate? What is the critical path? Every finding ships with a concrete fix, and the run gets a documented 0–100 health score with a **READY / NEEDS FIXES** verdict you can gate CI on (exit code 0/1).

> **Honest scope:** AgentTrace analyses exported traces *offline*. It does not instrument, run, or call your agent, and it never invents prices — cost is whatever the trace says it is. The bundled example traces are seeded synthetic runs of a fictional research agent, labelled synthetic everywhere they appear; no real agent was recorded.

> Built by **Ahmad Faraz Khan**, Senior Full-Stack AI Engineer, based in Islamabad, Pakistan, working with teams in Rawalpindi, across Pakistan, and remote worldwide.

![Token burn-down vs budget cap](outputs/burndown_chart.png)

![Pathological run timeline](outputs/timeline_chart.png)

![CLI output](outputs/cli_output.png)

## The problem

Most agent demos stop at "the agent answered". Production agents fail differently: they call the same search six times with identical arguments while the context (and the bill) grows every loop, they retry a rate-limited API with no backoff until the run times out, and the token budget is discovered only on the invoice. Tracing platforms show you a waterfall; they rarely tell you *what to fix*. AgentTrace is the deterministic analysis layer on top of any exported trace: no model, no black box, every threshold readable in `CONFIG` and every health deduction documented — the same trace always produces the same report.

- **Loop detection** — same tool + identical (normalised) arguments ≥ 3 times, with wasted milliseconds and dollars quantified.
- **Cycle detection** — repeated tool cycles *with identical arguments* (search→fetch with different queries is normal research and does not flag; a test pins that).
- **Retry-storm detection** — ≥ 4 errors on one tool inside 30 s, with error classes attached.
- **Cost & latency breakdown** — per step type and per tool: count, errors, total/mean/p50/p95/max duration, tokens, cost.
- **Budget burn-down** — cumulative tokens vs cap, first overrun step, burn rate per step, and the projected cap-crossing step from the observed rate.
- **Error classification** — `timeout` / `rate_limit` / `parse_error` / `tool_error` / `unknown` from the message, so fixes target the right failure.
- **Critical path** — longest parent chain by summed duration: the latency backbone of the run.
- **Health score** — starts at 100; documented deductions (loop −25 capped 40, cycle −15 capped 30, retry storm −20 capped 30, budget overrun −20, error rate × 20, p95 latency −10, cost concentration −5). READY requires ≥ 80 and no critical finding.

## Features

| Area | What it does |
|---|---|
| Input | Trace JSON (schema below); validation with precise errors (bad type/status, duplicate ids, unknown/self parents, negative timings) |
| Findings | Loop, cycle, retry storm, budget overrun, p95 latency, cost concentration — each with severity, evidence and a concrete fix |
| Reports | JSON + Markdown, plus a human CLI summary; exit code 0 = READY, 1 = NEEDS FIXES, 2 = bad input |
| Samples | Two seeded synthetic traces: one healthy, one pathological (loop + retry storm + parse error + budget overrun) |
| Dependencies | None at runtime. Pillow only to regenerate demo charts |

## Architecture

```mermaid
flowchart LR
    A[Exported trace JSON<br/>llm / tool / plan steps] --> B[trace.py<br/>validate + sort]
    B --> C[analysis.py]
    C --> C1[loops + cycles]
    C --> C2[retry storms<br/>+ error classes]
    C --> C3[cost / latency<br/>p50 · p95 breakdown]
    C --> C4[budget burn-down<br/>+ projected overrun]
    C --> C5[critical path]
    C1 & C2 & C3 & C4 & C5 --> D[health score<br/>documented deductions]
    D --> E[report.py<br/>JSON + Markdown]
    D --> F[cli.py<br/>summary + exit code]
```

## Measured results (seeded synthetic traces)

Both traces analysed in **5.4 ms** total, zero runtime dependencies. Numbers reproduce exactly via `python scripts/run_demo.py` (`outputs/measured.json`).

| Metric | Healthy run | Pathological run |
|---|---|---|
| Steps / wall time | 13 steps · 13.1 s | 24 steps · 59.6 s |
| Tokens vs 60,000 cap | 15,216 (25.4%) | **126,584 (211.0%)**, cap first crossed at step #12 |
| Cost (trace-supplied) | $0.0678 | $0.5322 vs $0.25 cap |
| Errors | 0 | 7 (3 timeout, 3 rate_limit, 1 parse_error) |
| Findings | none | 2 loops (search ×6, CRM API ×6), 1 retry storm, 1 budget overrun |
| Health / verdict | **100.0 · READY** | **14.2 · NEEDS FIXES** |
| Critical path | 2,580 ms | 10,120 ms (plan → slow fetch) |

The pathological run's repeats alone wasted 16,958 ms (CRM API) + 6,574 ms (search) before the budget finding even fires — that is the invoice-and-latency leak this tool exists to surface.

## Trace format

```json
{
  "run_id": "run-123",
  "agent": "research-agent",
  "budget_tokens": 60000,
  "budget_usd": 2.00,
  "steps": [
    {"id": "s1", "type": "plan", "name": "plan_task", "started_ms": 0,
     "duration_ms": 480, "tokens_in": 1100, "tokens_out": 260,
     "cost_usd": 0.0051, "status": "ok", "args": "", "parent_id": null,
     "error": null},
    {"id": "s2", "type": "tool", "name": "search_web", "started_ms": 600,
     "duration_ms": 900, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
     "status": "ok", "args": "query='agent observability'",
     "parent_id": "s1", "error": null}
  ]
}
```

`started_ms` is an offset from run start. Adapters from LangGraph / LangChain / OpenTelemetry exports are a thin mapping onto these fields (see Roadmap).

## Setup

Windows (PowerShell):

```powershell
git clone https://github.com/AhmadFarazKha/agenttrace-ai
cd agenttrace-ai
py -m agenttrace --sample pathological
py -m unittest discover -s tests
```

Linux / macOS:

```bash
git clone https://github.com/AhmadFarazKha/agenttrace-ai
cd agenttrace-ai
python3 -m agenttrace --sample pathological
python3 -m unittest discover -s tests
```

No install step and no dependencies for the analyser. To regenerate the demo charts/reports: `pip install Pillow` then `python scripts/run_demo.py`.

## Usage

```bash
# Analyse your exported trace, write both reports
python -m agenttrace my_trace.json --json report.json --md report.md

# Override caps from the CLI (CI budget gate)
python -m agenttrace my_trace.json --budget-tokens 60000 --budget-usd 2.00
echo $?   # 0 = READY, 1 = NEEDS FIXES, 2 = bad input

# Bundled synthetic samples
python -m agenttrace --sample healthy
python -m agenttrace --sample pathological
```

Library use:

```python
from agenttrace import load_trace, analyse, render_markdown

report = analyse(load_trace("my_trace.json"))
print(report.health_score, report.verdict)
for finding in report.findings:
    print(finding.kind, finding.message, "->", finding.fix)
```

## Tests

51 tests, all passing (`python -m unittest discover -s tests`): percentile maths, error taxonomy, trace validation, loop/cycle/retry-storm detection including the false-positive guards (different-args patterns must not flag), budget overrun/projection, breakdown, critical path, sample verdicts, report rendering, and CLI exit codes.

## Limitations

- Offline analysis of exported traces only — no instrumentation, no live tailing, no agent execution.
- Cost uses trace-supplied prices; if your exporter records $0 for tools, cost findings only cover what was recorded.
- Loop/cycle detection keys on the argument *summary string*; semantically-equal but textually different arguments will not match.
- Error classification is keyword-based on the message; exotic provider wording lands in `unknown` rather than being guessed.
- The health score is a documented heuristic for triage and CI gating, not a statistical quality model.

## Roadmap

- Importers: OpenTelemetry GenAI spans, LangSmith/LangGraph run exports, OpenAI Agents SDK traces.
- Multi-run comparison: health/cost/latency drift across a run cohort, regression alerts.
- Context-growth analysis: which tool outputs bloat the next LLM call.
- HTML report with an interactive timeline.

## Credits & licences

- Pure Python standard library; demo charts rendered with [Pillow](https://python-pillow.org/) (HPND licence).
- Sample traces are original seeded synthetic data generated by `agenttrace/sample.py`.
- This project: MIT licence (see `LICENSE`).

## Author

**Ahmad Faraz Khan** — Senior Full-Stack AI Engineer specialising in LLM agents, RAG, AI automation/observability, computer vision and full-stack AI products. Based in Islamabad, Pakistan; working with teams in Rawalpindi and across Pakistan; open to AI Engineer / LLM Engineer roles, remote worldwide.

GitHub: https://github.com/AhmadFarazKha/agenttrace-ai
