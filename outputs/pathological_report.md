# AgentTrace report — synthetic-pathological-001

- **Agent:** research-agent  ·  **synthetic sample trace**
- **Verdict:** NEEDS FIXES  ·  **Health score:** 14.2/100
- **Steps:** 24  ·  **Wall time:** 59.6 s  ·  **Tokens:** 126,584  ·  **Cost (trace-supplied):** $0.5322
- **Errors:** 7 (29%) {'parse_error': 1, 'rate_limit': 3, 'timeout': 3}

## Findings

### [CRITICAL] loop

Tool 'crm_api' called 6x with identical arguments (endpoint='/v2/customers?limit=500'); repeats wasted 16,958 ms and $0.0000.

**Fix:** Memoise 'crm_api' results per argument set, or add a no-progress guard: if the same tool+args repeats, force the planner to change strategy or stop.

### [CRITICAL] loop

Tool 'search_web' called 6x with identical arguments (query='agent observability best practices'); repeats wasted 6,574 ms and $0.0000.

**Fix:** Memoise 'search_web' results per argument set, or add a no-progress guard: if the same tool+args repeats, force the planner to change strategy or stop.

### [CRITICAL] retry_storm

Tool 'crm_api' failed 6x (6 within 30s; classes: {'timeout': 3, 'rate_limit': 3}). Retries are burning latency and budget without backoff.

**Fix:** Cap retries on 'crm_api' (e.g. 3) with exponential backoff + jitter, add a circuit breaker, and surface the failure to the planner instead of retrying blind.

### [CRITICAL] budget_overrun

Budget exceeded: 126,584 tokens vs cap 60,000 (211.0%), first crossed at step #12 (s12); cost $0.5322 vs cap $0.25.

**Fix:** Enforce a hard token/cost budget in the agent loop with a soft warning at 80%, summarise or truncate tool outputs before they re-enter the context, and stop or degrade gracefully at the cap instead of discovering it after.

## Health-score deductions

| Kind | Points deducted |
|---|---|
| budget_overrun | 20 |
| loop | 40 |
| retry_storm | 20 |
| error_rate | 5.8 |

## Cost & latency by step type

| Type | Steps | Errors | Total ms | p50 ms | p95 ms | Tokens | Cost $ |
|---|---|---|---|---|---|---|---|
| llm | 9 | 0 | 19,687 | 2,188 | 3,080 | 124,944 | 0.5260 |
| plan | 1 | 0 | 520 | 520 | 520 | 1,640 | 0.0062 |
| tool | 14 | 7 | 37,782 | 2,116 | 6,080 | 0 | 0.0000 |

## Cost & latency by tool

| Tool | Calls | Errors | Total ms | p95 ms | Cost $ |
|---|---|---|---|---|---|
| crm_api | 6 | 6 | 20,381 | 4,035 | 0.0000 |
| fetch_page | 1 | 0 | 9,600 | 9,600 | 0.0000 |
| parse_json | 1 | 1 | 140 | 140 | 0.0000 |
| search_web | 6 | 0 | 7,661 | 1,529 | 0.0000 |

## Budget

- Token budget: 126,584 / 60,000 (211.0%), burn rate 5,274 tokens/step, projected cap crossing at step #12, actually crossed at step #12 (s12).
- USD budget: $0.5322 / $0.25.

## Critical path

plan_task -> fetch_page (10,120 ms of summed step duration along the longest parent chain).

---
*AgentTrace analyses exported traces offline; it does not instrument or run the agent, and cost uses trace-supplied prices.*
