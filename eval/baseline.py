"""Ablation: the same model on its own vs Redline, on the synthetic set.

    python eval/baseline.py                 # uses cached raw outputs; calls the model only for missing cases
    python eval/baseline.py --limit 20      # quick partial run

The LLM-only baseline gets exactly the lines Redline gets, numbered, with a ProcessBench-style
instruction (Zheng et al., 2024): find the EARLIEST wrong line, or say all are correct, and name the
misconception from the same catalog Redline uses. It runs at the model's default effort with no
tools and no answer. Redline's column is the deterministic engine (rules only, no AI hypotheses).

Every raw model response is cached in eval/results/raw/baseline_<model>.jsonl (one line per case,
keyed by the case's lines) so the numbers can be re-derived without new calls. Writes
eval/results/ablation.json, which eval/run.py folds into results.md and web/public/eval.json.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))
os.chdir(ROOT / "engine")
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / "engine" / ".env")

import main  # noqa: E402
from redline import ai  # noqa: E402
from redline.catalog import CATALOG  # noqa: E402
from redline.verifier import verify_lines  # noqa: E402

RAW = ROOT / "eval" / "results" / "raw"
OUT = ROOT / "eval" / "results" / "ablation.json"
IDS = sorted(CATALOG)

SYSTEM = (
    "You are checking a learner's step-by-step math working. Each line should follow correctly from the "
    "line before it (for an equation or inequality: same solution set; for an expression: equal; when "
    "line 1 is a function y = f(x) and later lines are dy/dx = ..., they must equal its derivative).\n\n"
    "Identify the EARLIEST line that contains an error. If every line is correct, answer null.\n"
    "If there is an error, also name the misconception that best explains it, choosing one id from this "
    "list (OTHER if none fits, NONE if every line is correct):\n" + "\n".join(f"- {k}: {CATALOG[k]['name']}" for k in IDS)
)
SCHEMA = {
    "type": "object",
    "properties": {
        "earliest_error_line": {"type": ["integer", "null"]},
        "misconception": {"type": "string", "enum": [*IDS, "OTHER", "NONE"]},
    },
    "required": ["earliest_error_line", "misconception"],
    "additionalProperties": False,
}


def key(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def ask(lines: list[str], model: str) -> dict:
    import anthropic

    client = anthropic.Anthropic(timeout=120.0, max_retries=3)
    user = "Learner's working, one step per line:\n" + "\n".join(f"Line {i + 1}: {t}" for i, t in enumerate(lines))
    t0 = time.perf_counter()
    resp = client.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
    )
    text = next((b.text for b in resp.content if b.type == "text"), "")
    return {
        "lines": lines,
        "raw_text": text,
        "model_returned": resp.model,
        "stop_reason": resp.stop_reason,
        "usage": {"input": resp.usage.input_tokens, "output": resp.usage.output_tokens},
        "ms": round((time.perf_counter() - t0) * 1000),
        "at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
    }


def load_cache(path: Path) -> dict:
    if not path.exists():
        return {}
    return {json.loads(ln)["key"]: json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()}


def _line(rec):
    try:
        return json.loads(rec["raw_text"]).get("earliest_error_line")
    except (TypeError, KeyError, json.JSONDecodeError):
        return "missing"


def redline(case: dict) -> tuple[int | None, str | None]:
    real, ai.available = ai.available, lambda: False  # rules only: deterministic and offline
    try:
        r = verify_lines(None, case["lines"])
        d, _ = main._diagnosis(r)
    finally:
        ai.available = real
    return r.first_error_index, d.id if d else None


def topic(case: dict) -> str:
    s = case["seed"].split("-")[0]
    return {"deriv": "derivatives", "ineq": "inequalities"}.get(s, "algebra")


def score(rows: list[dict], who: str) -> dict:
    err = [r for r in rows if r["truth_line"] is not None]
    ok = [r for r in rows if r["truth_line"] is None]
    loc = sum(r[f"{who}_line"] == r["truth_line"] for r in err)
    named = sum(r[f"{who}_line"] == r["truth_line"] and r[f"{who}_mid"] == r["truth_mid"] for r in err)
    fa = sum(r[f"{who}_line"] is not None for r in ok)
    pct = lambda a, b: round(100 * a / b, 1) if b else None  # noqa: E731
    return {
        "first_wrong_line_pct": pct(loc, len(err)),
        "false_alarm_pct": pct(fa, len(ok)),
        "misconception_pct": pct(named, len(err)),
        "n_errors": len(err),
        "n_correct": len(ok),
    }


def main_(limit: int | None, workers: int, run: int = 1) -> None:
    model = ai.MODEL
    cases = json.loads((ROOT / "eval" / "synthetic.json").read_text(encoding="utf-8"))[: limit or None]
    RAW.mkdir(parents=True, exist_ok=True)
    cache_path = RAW / f"baseline_{model}.jsonl" if run == 1 else RAW / f"baseline_{model}_run{run}.jsonl"
    cache = load_cache(cache_path)
    todo = [c for c in cases if key(c["lines"]) not in cache]
    print(f"{len(cases)} cases, {len(cases) - len(todo)} cached, {len(todo)} to call {model}", flush=True)

    def one(c):
        for attempt in range(3):
            try:
                rec = ask(c["lines"], model)
                return {"key": key(c["lines"]), **rec}
            except Exception as e:  # noqa: BLE001 - record and retry; failures are reported, not hidden
                err = f"{type(e).__name__}: {e}"[:300]
                time.sleep(5 * (attempt + 1))
        return {"key": key(c["lines"]), "lines": c["lines"], "error": err}

    with ThreadPoolExecutor(workers) as ex, cache_path.open("a", encoding="utf-8") as f:
        for i, rec in enumerate(ex.map(one, todo)):
            if "error" not in rec:  # only real responses go in the cache
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                cache[rec["key"]] = rec
            else:
                print("API failure:", rec["error"], flush=True)
            if (i + 1) % 20 == 0:
                print(f"  {i + 1}/{len(todo)}", flush=True)

    rows, failures = [], 0
    for c in cases:
        rec = cache.get(key(c["lines"]))
        if rec is None:
            failures += 1
            continue
        try:
            out = json.loads(rec["raw_text"])
        except json.JSONDecodeError:
            out = {"earliest_error_line": "unparseable", "misconception": None}
        ln = out.get("earliest_error_line")
        r_line, r_mid = redline(c)
        rows.append(
            {
                "seed": c["seed"],
                "topic": topic(c),
                "lines": c["lines"],
                "truth_line": c["first_error"],
                "truth_mid": c["misconception"],
                "llm_line": ln - 1 if isinstance(ln, int) else None,
                "llm_mid": None if out.get("misconception") == "NONE" else out.get("misconception"),
                "redline_line": r_line,
                "redline_mid": r_mid,
            }
        )
    if run != 1:
        print(f"run {run} cached in {cache_path}; summary is computed from run 1 plus every extra run file")
        return
    extra = sorted(RAW.glob(f"baseline_{model}_run*.jsonl"))
    reruns = [load_cache(pth) for pth in extra]
    stable = [
        all(_line(rr.get(key(c["lines"]))) == _line(cache.get(key(c["lines"]))) for rr in reruns)
        for c in cases
        if all(key(c["lines"]) in rr for rr in reruns) and key(c["lines"]) in cache
    ]
    recs = [cache[key(c["lines"])] for c in cases if key(c["lines"]) in cache]
    import statistics

    llm_cost = {
        "p50_ms": round(statistics.median(r["ms"] for r in recs)) if recs else None,
        "input_tokens_total": sum(r["usage"]["input"] for r in recs),
        "output_tokens_total": sum(r["usage"]["output"] for r in recs),
        "same_line_across_runs_pct": round(100 * sum(stable) / len(stable), 1) if stable and reruns else None,
        "runs_compared": 1 + len(reruns),
    }
    t0 = time.perf_counter()
    for c in cases:
        redline(c)
    redline_ms = round(1000 * (time.perf_counter() - t0) / max(len(cases), 1), 1)
    models_seen = sorted({cache[key(c["lines"])]["model_returned"] for c in cases if key(c["lines"]) in cache})
    result = {
        "set": "synthetic",
        "date": datetime.date.today().isoformat(),
        "model": model,
        "models_returned": models_seen,
        "n": len(rows),
        "api_failures": failures,
        "prompt": "ProcessBench-style: earliest wrong line or null, plus a misconception id from Redline's catalog; same typed lines; default effort; JSON schema output.",
        "raw_cache": str(cache_path.relative_to(ROOT)).replace("\\", "/"),
        "llm_only": score(rows, "llm") | llm_cost,
        "redline": score(rows, "redline") | {"mean_ms_per_case": redline_ms, "model_calls": 0, "same_line_across_runs_pct": 100.0},
        "by_topic": {
            t: {"n": len(sub), "llm_only": score(sub, "llm"), "redline": score(sub, "redline")}
            for t in ("algebra", "derivatives", "inequalities")
            if (sub := [r for r in rows if r["topic"] == t])
        },
        "llm_mistakes": [r for r in rows if r["llm_line"] != r["truth_line"]][:40],
        "redline_mistakes": [r for r in rows if r["redline_line"] != r["truth_line"] or (r["truth_mid"] and r["redline_mid"] != r["truth_mid"])][:40],
    }
    OUT.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("model", "models_returned", "n", "api_failures", "llm_only", "redline", "by_topic")}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--run", type=int, default=1, help="2, 3...: repeat the LLM calls into a separate cache to measure consistency")
    a = ap.parse_args()
    main_(a.limit, a.workers, a.run)
