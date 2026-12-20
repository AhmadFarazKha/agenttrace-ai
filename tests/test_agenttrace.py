"""AgentTrace tests — run: python -m pytest tests/ -q  (or unittest)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agenttrace.analysis import (analyse, breakdown, budget_analysis,
                                 classify_error, critical_path,
                                 detect_cycles, detect_loops,
                                 detect_retry_storms, percentile)
from agenttrace.cli import main as cli_main
from agenttrace.report import render_json, render_markdown
from agenttrace.sample import generate_samples
from agenttrace.trace import load_trace, parse_trace


def step(i, type_="tool", name="search_web", started=None, dur=1000,
         tin=0, tout=0, cost=0.0, status="ok", args="", parent=None,
         error=None):
    return {"id": f"s{i}", "type": type_, "name": name,
            "started_ms": (i - 1) * 1100 if started is None else started,
            "duration_ms": dur, "tokens_in": tin, "tokens_out": tout,
            "cost_usd": cost, "status": status, "args": args,
            "parent_id": parent, "error": error}


def trace(steps, **kw):
    return parse_trace({"run_id": "t", "agent": "a", "steps": steps, **kw})


class TestPercentile(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(percentile([], 95), 0.0)

    def test_single(self):
        self.assertEqual(percentile([42], 50), 42.0)

    def test_median(self):
        self.assertEqual(percentile([1, 2, 3, 4, 5], 50), 3.0)

    def test_p95_interpolates(self):
        self.assertAlmostEqual(percentile(list(range(101)), 95), 95.0)

    def test_min_max(self):
        self.assertEqual(percentile([5, 1, 9], 0), 1.0)
        self.assertEqual(percentile([5, 1, 9], 100), 9.0)


class TestClassifyError(unittest.TestCase):
    def test_timeout(self):
        self.assertEqual(classify_error("Request timed out"), "timeout")
        self.assertEqual(classify_error("504 Gateway"), "timeout")

    def test_rate_limit(self):
        self.assertEqual(classify_error("429 Too Many Requests"),
                         "rate_limit")

    def test_parse(self):
        self.assertEqual(classify_error("JSONDecodeError: bad"),
                         "parse_error")

    def test_tool_error(self):
        self.assertEqual(classify_error("API error 503"), "tool_error")

    def test_unknown_and_none(self):
        self.assertEqual(classify_error("something odd"), "unknown")
        self.assertEqual(classify_error(None), "unknown")
        self.assertEqual(classify_error(""), "unknown")


class TestTraceValidation(unittest.TestCase):
    def test_missing_steps(self):
        with self.assertRaises(ValueError):
            parse_trace({"run_id": "x"})

    def test_empty_steps(self):
        with self.assertRaises(ValueError):
            parse_trace({"steps": []})

    def test_bad_type(self):
        with self.assertRaises(ValueError):
            trace([step(1, type_="magic")])

    def test_bad_status(self):
        with self.assertRaises(ValueError):
            trace([step(1, status="maybe")])

    def test_missing_field(self):
        bad = step(1)
        del bad["duration_ms"]
        with self.assertRaises(ValueError):
            trace([bad])

    def test_duplicate_ids(self):
        with self.assertRaises(ValueError):
            trace([step(1), step(1)])

    def test_unknown_parent(self):
        with self.assertRaises(ValueError):
            trace([step(1, parent="nope")])

    def test_self_parent(self):
        with self.assertRaises(ValueError):
            trace([step(1, parent="s1")])

    def test_negative_duration(self):
        with self.assertRaises(ValueError):
            trace([step(1, dur=-5)])

    def test_sorted_by_start(self):
        t = trace([step(2, started=5000), step(1, started=0)])
        self.assertEqual([s.id for s in t.steps], ["s1", "s2"])

    def test_totals(self):
        t = trace([step(1, tin=100, tout=50, cost=0.01),
                   step(2, tin=200, tout=0, cost=0.02)])
        self.assertEqual(t.total_tokens, 350)
        self.assertAlmostEqual(t.total_cost_usd, 0.03)


class TestLoops(unittest.TestCase):
    def test_loop_detected(self):
        t = trace([step(i, args="query='x'") for i in range(1, 5)])
        findings = detect_loops(t)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].kind, "loop")
        self.assertEqual(len(findings[0].step_ids), 4)

    def test_two_repeats_not_a_loop(self):
        t = trace([step(i, args="query='x'") for i in range(1, 3)])
        self.assertEqual(detect_loops(t), [])

    def test_different_args_not_a_loop(self):
        t = trace([step(i, args=f"query='{i}'") for i in range(1, 6)])
        self.assertEqual(detect_loops(t), [])

    def test_args_normalised(self):
        t = trace([step(1, args="Query='X'"), step(2, args=" query='x' "),
                   step(3, args="query='x'")])
        self.assertEqual(len(detect_loops(t)), 1)

    def test_llm_steps_not_loops(self):
        t = trace([step(i, type_="llm", name="gpt", args="same")
                   for i in range(1, 6)])
        self.assertEqual(detect_loops(t), [])


class TestCycles(unittest.TestCase):
    def test_cycle_same_args(self):
        steps = []
        for i in range(3):
            steps.append(step(len(steps) + 1, name="search_web",
                              args="query='x'"))
            steps.append(step(len(steps) + 1, name="fetch_page",
                              args="url='u'"))
        kinds = [f.kind for f in detect_cycles(trace(steps))]
        self.assertIn("cycle", kinds)

    def test_pattern_different_args_not_cycle(self):
        steps = []
        for i in range(3):
            steps.append(step(len(steps) + 1, name="search_web",
                              args=f"query='{i}'"))
            steps.append(step(len(steps) + 1, name="fetch_page",
                              args=f"url='{i}'"))
        self.assertEqual(detect_cycles(trace(steps)), [])


class TestRetryStorms(unittest.TestCase):
    def test_storm_detected(self):
        t = trace([step(i, name="crm_api", status="error",
                        error="timed out") for i in range(1, 6)])
        findings = detect_retry_storms(t)
        self.assertEqual(len(findings), 1)
        self.assertIn("timeout", findings[0].message)

    def test_spread_out_errors_not_storm(self):
        t = trace([step(i, name="crm_api", status="error",
                        started=(i - 1) * 60_000, error="timed out")
                   for i in range(1, 6)])
        self.assertEqual(detect_retry_storms(t), [])

    def test_few_errors_not_storm(self):
        t = trace([step(i, name="crm_api", status="error",
                        error="timed out") for i in range(1, 4)])
        self.assertEqual(detect_retry_storms(t), [])


class TestBudget(unittest.TestCase):
    def test_overrun_step(self):
        t = trace([step(i, type_="llm", name="gpt", tin=1000)
                   for i in range(1, 6)], budget_tokens=2500)
        b = budget_analysis(t)
        self.assertTrue(b["token_budget_exceeded"])
        self.assertEqual(b["overrun_index"], 3)
        self.assertEqual(b["overrun_step_id"], "s3")

    def test_inside_budget(self):
        t = trace([step(1, type_="llm", name="gpt", tin=100)],
                  budget_tokens=1000)
        b = budget_analysis(t)
        self.assertFalse(b["token_budget_exceeded"])
        self.assertIsNone(b["overrun_step_id"])
        self.assertEqual(b["budget_used_pct"], 10.0)

    def test_projection(self):
        t = trace([step(i, type_="llm", name="gpt", tin=1000)
                   for i in range(1, 3)], budget_tokens=10000)
        self.assertEqual(budget_analysis(t)["projected_overrun_step"], 10)

    def test_no_budget(self):
        b = budget_analysis(trace([step(1)]))
        self.assertFalse(b["token_budget_exceeded"])
        self.assertIsNone(b["projected_overrun_step"])

    def test_usd_budget(self):
        t = trace([step(1, cost=0.60), step(2, cost=0.60)],
                  budget_usd=1.0)
        self.assertTrue(budget_analysis(t)["usd_budget_exceeded"])

    def test_series_cumulative(self):
        t = trace([step(i, type_="llm", name="gpt", tin=100, cost=0.1)
                   for i in range(1, 4)])
        series = budget_analysis(t)["series"]
        self.assertEqual([p["cumulative_tokens"] for p in series],
                         [100, 200, 300])
        self.assertAlmostEqual(series[-1]["cumulative_cost_usd"], 0.3)


class TestBreakdownAndPath(unittest.TestCase):
    def test_breakdown_by_type(self):
        t = trace([step(1, type_="llm", name="gpt", dur=1000, tin=10),
                   step(2, dur=2000), step(3, dur=3000, status="error",
                                             error="timed out")])
        by = breakdown(t.steps, lambda s: s.type)
        self.assertEqual(by["tool"]["count"], 2)
        self.assertEqual(by["tool"]["errors"], 1)
        self.assertEqual(by["tool"]["duration_ms_p50"], 2500.0)
        self.assertEqual(by["llm"]["tokens"], 10)

    def test_critical_path(self):
        t = trace([step(1, type_="plan", name="plan", dur=100),
                   step(2, dur=500, parent="s1"),
                   step(3, dur=900, parent="s2"),
                   step(4, dur=200, parent="s1")])
        cp = critical_path(t)
        self.assertEqual(cp["step_ids"], ["s1", "s2", "s3"])
        self.assertEqual(cp["duration_ms"], 1500.0)


class TestSamplesAndVerdict(unittest.TestCase):
    def setUp(self):
        self.samples = generate_samples()

    def test_healthy_ready(self):
        r = analyse(parse_trace(self.samples["healthy"]))
        self.assertEqual(r.verdict, "READY")
        self.assertEqual(r.health_score, 100.0)
        self.assertEqual(r.findings, [])

    def test_pathological_needs_fixes(self):
        r = analyse(parse_trace(self.samples["pathological"]))
        self.assertEqual(r.verdict, "NEEDS FIXES")
        self.assertLess(r.health_score, 50)
        kinds = {f.kind for f in r.findings}
        self.assertTrue({"loop", "retry_storm", "budget_overrun"} <= kinds)

    def test_pathological_error_classes(self):
        r = analyse(parse_trace(self.samples["pathological"]))
        self.assertEqual(r.errors["by_class"],
                         {"parse_error": 1, "rate_limit": 3, "timeout": 3})

    def test_every_finding_has_fix(self):
        r = analyse(parse_trace(self.samples["pathological"]))
        for f in r.findings:
            self.assertTrue(len(f.fix) > 30, f.kind)

    def test_deterministic(self):
        a = analyse(parse_trace(self.samples["pathological"])).to_dict()
        b = analyse(parse_trace(self.samples["pathological"])).to_dict()
        self.assertEqual(a, b)

    def test_samples_labelled_synthetic(self):
        for data in self.samples.values():
            self.assertTrue(data["synthetic"])


class TestReportsAndCli(unittest.TestCase):
    def test_json_report(self):
        r = analyse(parse_trace(generate_samples()["pathological"]))
        data = json.loads(render_json(r))
        self.assertEqual(data["verdict"], "NEEDS FIXES")
        self.assertIn("critical_path", data)
        self.assertIn("by_tool", data)

    def test_markdown_report(self):
        r = analyse(parse_trace(generate_samples()["pathological"]))
        md = render_markdown(r)
        self.assertIn("NEEDS FIXES", md)
        self.assertIn("**Fix:**", md)
        self.assertIn("synthetic", md)

    def test_cli_sample_exit_codes(self):
        self.assertEqual(cli_main(["--sample", "healthy"]), 0)
        self.assertEqual(cli_main(["--sample", "pathological"]), 1)

    def test_cli_file_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "t.json"
            trace_path.write_text(json.dumps(
                generate_samples()["healthy"]), encoding="utf-8")
            out_json, out_md = Path(tmp) / "r.json", Path(tmp) / "r.md"
            code = cli_main([str(trace_path), "--json", str(out_json),
                             "--md", str(out_md)])
            self.assertEqual(code, 0)
            self.assertTrue(out_json.exists() and out_md.exists())
            self.assertEqual(load_trace(trace_path).run_id,
                             "synthetic-healthy-001")

    def test_cli_missing_file(self):
        self.assertEqual(cli_main(["/nonexistent/trace.json"]), 2)

    def test_cli_budget_override(self):
        code = cli_main(["--sample", "healthy",
                         "--budget-tokens", "1000"])
        self.assertEqual(code, 1)  # override makes healthy run overrun


if __name__ == "__main__":
    unittest.main()
