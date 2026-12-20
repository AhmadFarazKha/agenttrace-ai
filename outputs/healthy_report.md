# AgentTrace report — synthetic-healthy-001

- **Agent:** research-agent  ·  **synthetic sample trace**
- **Verdict:** READY  ·  **Health score:** 100.0/100
- **Steps:** 13  ·  **Wall time:** 13.1 s  ·  **Tokens:** 15,216  ·  **Cost (trace-supplied):** $0.0678
- **Errors:** 0 (0%) 

## Findings

No findings. No loops, retry storms, budget overruns or latency/cost hotspots detected.

## Cost & latency by step type

| Type | Steps | Errors | Total ms | p50 ms | p95 ms | Tokens | Cost $ |
|---|---|---|---|---|---|---|---|
| llm | 5 | 0 | 6,263 | 1,168 | 1,914 | 13,856 | 0.0627 |
| plan | 1 | 0 | 480 | 480 | 480 | 1,360 | 0.0051 |
| tool | 7 | 0 | 5,070 | 716 | 1,020 | 0 | 0.0000 |

## Cost & latency by tool

| Tool | Calls | Errors | Total ms | p95 ms | Cost $ |
|---|---|---|---|---|---|
| fetch_page | 3 | 0 | 2,214 | 995 | 0.0000 |
| save_report | 1 | 0 | 320 | 320 | 0.0000 |
| search_web | 3 | 0 | 2,536 | 969 | 0.0000 |

## Budget

- Token budget: 15,216 / 60,000 (25.4%), burn rate 1,170 tokens/step, projected cap crossing at step #52, never crossed.
- USD budget: $0.0678 / $1.00.

## Critical path

plan_task -> gpt-reasoner (2,580 ms of summed step duration along the longest parent chain).

---
*AgentTrace analyses exported traces offline; it does not instrument or run the agent, and cost uses trace-supplied prices.*
