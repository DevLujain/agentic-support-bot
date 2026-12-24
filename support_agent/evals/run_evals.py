"""
run_evals.py
------------
Runs every test case in cases.jsonl through the agent and scores the answers.

Each case says:
  - expect_tools:      tools the agent must call (an empty list means none needed)
  - forbid_tools:      tools it must NOT call (e.g. no ticket for a simple question)
  - expect_args:       arguments a tool must get (e.g. lookup_order with ORD1001)
  - must_contain:      text the answer must include (all of them)
  - must_contain_any:  the answer must include at least one of these
  - must_not_contain:  text the answer must not include (e.g. invented tracking)
  - turns:             (optional) several messages sent one after another in the
                       same conversation; only the last answer and its tools are checked

The checks are plain code, not another AI, so the score is the same every time
you run it on the same answers.

Usage (from the support_agent folder):
    python -m evals.run_evals                 # real Claude if ANTHROPIC_API_KEY is set, else mock
    python -m evals.run_evals --mode mock     # free, keyword-based mock agent
    python -m evals.run_evals --mode real     # real Claude model (uses API credits)
    python -m evals.run_evals --only order    # one category
    python -m evals.run_evals --min-score 0.8 # exit with an error if the score is lower (for CI)

Results are saved in evals/results/: a JSON file per run and latest.md.
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# Use a fresh copy of the database for every run, so tickets created by the
# tests never end up in the real database. Must be set before importing app.
_tmpdir = tempfile.mkdtemp(prefix="support-evals-")
os.environ["SUPPORT_DB_PATH"] = os.path.join(_tmpdir, "eval.db")
sys.path.insert(0, ROOT)

from app.database import init_db  # noqa: E402
from app.mock_agent import MockAgent  # noqa: E402
from app.toolbox import build_toolbox  # noqa: E402


def load_cases(path, only=None):
    with open(path) as f:
        cases = [json.loads(line) for line in f if line.strip()]
    if only:
        cases = [c for c in cases if c["category"] == only or c["id"] == only]
    return cases


def grade(case, reply, tools_used):
    """Return a list of failed checks (empty list = the case passed)."""
    fails = []
    text = (reply or "").lower()
    called = [t["tool"] for t in tools_used]

    for tool in case.get("expect_tools", []):
        if tool not in called:
            fails.append(f"did not call {tool}")
    if case.get("expect_tools") == [] and "no_tool" == case["category"] and called:
        fails.append(f"called tools when none were needed: {called}")
    for tool in case.get("forbid_tools", []):
        if tool in called:
            fails.append(f"called {tool} but should not have")

    for tool, want in (case.get("expect_args") or {}).items():
        calls = [t for t in tools_used if t["tool"] == tool]
        if calls and not any(
            all(str(t["input"].get(k, "")).replace(" ", "").upper() == str(v).upper()
                for k, v in want.items())
            for t in calls
        ):
            fails.append(f"{tool} got wrong arguments: {[t['input'] for t in calls]}")

    for s in case.get("must_contain", []):
        if s.lower() not in text:
            fails.append(f"answer missing '{s}'")
    any_of = case.get("must_contain_any")
    if any_of and not any(s.lower() in text for s in any_of):
        fails.append(f"answer has none of {any_of}")
    for s in case.get("must_not_contain", []):
        if s.lower() in text:
            fails.append(f"answer contains '{s}'")
    return fails


def build(mode, toolbox):
    if mode == "auto":
        mode = "real" if os.environ.get("ANTHROPIC_API_KEY") else "mock"
    if mode == "real":
        from app.agent import SupportAgent
        return "real", SupportAgent(toolbox=toolbox)
    return "mock", MockAgent(toolbox=toolbox)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["auto", "mock", "real"], default="auto")
    ap.add_argument("--cases", default=os.path.join(HERE, "cases.jsonl"))
    ap.add_argument("--only", help="run one category or one case id")
    ap.add_argument("--min-score", type=float, default=None)
    args = ap.parse_args()

    init_db()
    toolbox = build_toolbox()
    mode, agent = build(args.mode, toolbox)
    model = os.environ.get("SUPPORT_MODEL", "claude-sonnet-4-5-20250929") if mode == "real" else "mock"
    cases = load_cases(args.cases, args.only)

    print(f"Running {len(cases)} cases | agent: {mode} ({model}) | tools via: {toolbox.name}\n")
    results = []
    for case in cases:
        start = time.time()
        try:
            history = None
            for message in case.get("turns") or [case["question"]]:
                out = agent.run(message, history=history)
                history = out["history"]
            reply, tools_used = out["reply"], out["tools_used"]
            fails = grade(case, reply, tools_used)
        except Exception as e:  # noqa: BLE001 - a crash counts as a failed case
            reply, tools_used, fails = "", [], [f"error: {e}"]
        seconds = round(time.time() - start, 2)
        passed = not fails
        results.append({
            "id": case["id"], "category": case["category"], "question": case["question"],
            "passed": passed, "fails": fails, "reply": reply,
            "tools": [{"tool": t["tool"], "input": t["input"]} for t in tools_used],
            "seconds": seconds,
        })
        mark = "PASS" if passed else "FAIL"
        print(f"[{mark}] {case['id']:<20} {case['question'][:55]}")
        for f in fails:
            print(f"         - {f}")

    if hasattr(toolbox, "close"):
        toolbox.close()

    # ---- summary ----
    by_cat = defaultdict(lambda: [0, 0])
    for r in results:
        by_cat[r["category"]][0] += r["passed"]
        by_cat[r["category"]][1] += 1
    passed = sum(r["passed"] for r in results)
    total = len(results)
    score = passed / total if total else 0.0

    print(f"\nScore: {passed}/{total} passed ({score:.0%})")
    for cat, (p, n) in sorted(by_cat.items()):
        print(f"  {cat:<16} {p}/{n}")

    # ---- save ----
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run = {"timestamp": stamp, "mode": mode, "model": model, "tools_via": toolbox.name,
           "passed": passed, "total": total, "score": round(score, 3),
           "by_category": {c: {"passed": p, "total": n} for c, (p, n) in by_cat.items()},
           "results": results}
    with open(os.path.join(HERE, "results", f"{stamp}_{mode}.json"), "w") as f:
        json.dump(run, f, indent=2)
    with open(os.path.join(HERE, "results", "latest.md"), "w") as f:
        f.write(f"# Latest eval run\n\n- Date (UTC): {stamp}\n- Agent: {mode} ({model})\n"
                f"- Tools via: {toolbox.name}\n- **Score: {passed}/{total} ({score:.0%})**\n\n")
        f.write("| Category | Passed |\n|---|---|\n")
        for cat, (p, n) in sorted(by_cat.items()):
            f.write(f"| {cat} | {p}/{n} |\n")
        failed = [r for r in results if not r["passed"]]
        if failed:
            f.write("\n## Failed cases\n\n")
            for r in failed:
                f.write(f"- **{r['id']}** - {r['question']}\n")
                for x in r["fails"]:
                    f.write(f"  - {x}\n")

    shutil.rmtree(_tmpdir, ignore_errors=True)
    if args.min_score is not None and score < args.min_score:
        print(f"\nScore {score:.0%} is below the minimum {args.min_score:.0%}")
        sys.exit(1)


if __name__ == "__main__":
    main()
