"""AgentTrace AI — LLM agent run debugger / observability utility.

Analyses an exported agent trace (JSON steps: llm/tool/plan) offline:
loop and cycle detection, retry storms, cost & latency breakdown with
percentiles, token-budget burn-down with projected overrun, error
classification, critical path, and a documented 0-100 health score with
a READY / NEEDS FIXES verdict. Pure Python stdlib, zero dependencies.
It does not instrument or run the agent; cost uses trace-supplied prices.

Author: Ahmad Faraz Khan, Senior Full-Stack AI Engineer, Islamabad,
Pakistan (remote worldwide).
"""
from .analysis import CONFIG, analyse, classify_error, percentile
from .report import render_json, render_markdown
from .trace import Step, Trace, load_trace, parse_trace

__version__ = "1.0.0"
__all__ = ["CONFIG", "Step", "Trace", "analyse", "classify_error",
           "load_trace", "parse_trace", "percentile", "render_json",
           "render_markdown", "__version__"]
