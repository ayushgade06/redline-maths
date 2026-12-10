"""Tests for the AI OpenBuild additions: derivatives, inequalities, the "why" evidence,
the daily AI cap, and the invariant that model output never changes a verdict.

Model calls are monkeypatched (mocks only in tests); no test here calls the network.
"""

import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sympy import Symbol, diff, exp, log, simplify, sin, sqrt, tan
from sympy import cos as cos_

import main
from redline import ai, guard
from redline.malrules import bdiff, diagnose
from redline.safe_parse import ParseError, parse_line
from redline.verifier import solution_set, verify_lines, witness

client = TestClient(main.app)
x = Symbol("x", real=True)
ENGINE = Path(__file__).resolve().parents[1] / "redline"
ERRORS = json.loads((Path(__file__).parent / "data" / "errors.json").read_text(encoding="utf-8"))


def lines(*xs):
    return [{"id": f"l{i + 1}", "ascii": a} for i, a in enumerate(xs)]


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)


# ---------- parser: new tokens, hostile input ----------

ACCEPT = [
    "x^2 sin x",
    "xsin(x)",
    "e^x",
    "2e^(3x)",
    "x e^-x",
    "ln(x^2 + 1)",
    "tan(x) cos(x)",
    "-2x < 6",
    "x >= -3",
    "x ≤ 4",
    "x < -2 or x > 3",
]

HOSTILE = [
    "sin.__class__",
    "sin(x).__class__.__mro__",
    "__import__('os').system('ls')",
    "exp(exp(exp(exp(exp(exp(exp(x)))))))",
    "sinh(x)",
    "eval(x)",
    "lambda: sin(x)",
    "x^sin(x)",
    "sin(x)^99",
    "e^x^x",
    "sin(x); import os",
    "log(0)",
    "sin(x) = 1",
    "exp(x) > 2",
    "1 < x < 3",
    "x <> 3",
    "x < = 3 = 4",
    "getattr(sin, 'x')",
    "cos(x)[0]",
    "ln(x)" * 40,
]


@pytest.mark.parametrize("text", ACCEPT)
def test_new_tokens_accepted(text):
    parse_line(text)


@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_inputs_with_new_tokens_rejected(text):
    with pytest.raises(ParseError):
        parse_line(text)


def test_functions_are_not_letters_of_a_second_variable():
    assert verify_lines(None, ["y = x^2 sin(x)", "dy/dx = 2x sin(x) + x^2 cos(x)"]).variable == "x"


# ---------- derivatives ----------


@pytest.mark.parametrize(
    "f",
    [
        x**3 + 2 * x,
        x**2 * sin(x),
        sin(3 * x**2),
        (2 * x + 1) ** 5,
        x / (x + 1),
        x**2 * exp(x),
        log(x**2 + 1),
        tan(x) * x,
        sqrt(x**2 + 1),
        exp(-x) * cos_(2 * x),
    ],
)
def test_textbook_differentiator_matches_sympy(f):
    assert simplify(bdiff(f, x) - diff(f, x)) == 0


def test_task_auto_detects_derivative_notation_and_stays_backward_compatible():
    assert verify_lines(None, ["y = x^2", "dy/dx = 2x"]).task == "differentiate"
    assert verify_lines(None, ["f(x) = x^2", "f'(x) = 2x"]).task == "differentiate"
    assert verify_lines("Differentiate x^3", ["3x^2"]).final_correct is True
    assert verify_lines(None, ["2(x-3) = 10", "2x - 6 = 10"]).task == "solve"
    assert verify_lines(None, ["3(x+2) - 2(x-1)", "x + 8"]).task == "simplify"


def test_explicit_differentiate_task():
    r = verify_lines(None, ["x^3 + 2x", "3x^2 + 2"], task="differentiate")
    assert r.first_error_index is None and r.final_correct is True
    r = verify_lines(None, ["x^3 + 2x", "3x^2 + 3"], task="differentiate")
    assert r.first_error_index == 1


DERIV_NEGATIVES = {
    "DERIV_CHAIN_MISSING": [
        ("y = sin(3x^2)", "dy/dx = 3cos(x)"),
        ("y = (2x + 1)^5", "dy/dx = 5(2x + 1)^5"),
        ("y = x^2 sin(x)", "dy/dx = 2x cos(x)"),
    ],
    "DERIV_PRODUCT_AS_PRODUCT": [
        ("y = x^2 sin(x)", "dy/dx = x^2 cos(x)"),
        ("y = sin(3x^2)", "dy/dx = cos(3x^2)"),
        ("y = x e^x", "dy/dx = x e^x"),
    ],
    "DERIV_POWER_NO_REDUCE": [
        ("y = x^3 + 2x", "dy/dx = x^2 + 2"),
        ("y = 4x^5", "dy/dx = 5x^4"),
        ("y = (2x + 1)^5", "dy/dx = 5(2x + 1)^4"),
    ],
}


@pytest.mark.parametrize("rule,pair", [(r, p) for r, ps in DERIV_NEGATIVES.items() for p in ps])
def test_derivative_rules_have_no_false_matches(rule, pair):
    r = verify_lines(None, list(pair))
    assert r.first_error_index == 1
    d = diagnose(r.parsed[0], r.parsed[1])
    assert d is None or d.id != rule


@pytest.mark.parametrize(
    "pair",
    [
        ("y = x^2 sin(x)", "dy/dx = 2x sin(x) + x^2 cos(x)"),
        ("y = sin(3x^2)", "dy/dx = 6x cos(3x^2)"),
        ("y = x^3 + 2x", "dy/dx = 3x^2 + 2"),
    ],
)
def test_correct_derivatives_are_not_flagged(pair):
    r = verify_lines(None, list(pair))
    assert r.first_error_index is None and r.final_correct is True


# ---------- inequalities ----------

INEQ_NEGATIVES = [
    ["2x < 6", "x > 3"],  # flipped when dividing by a positive: a different mistake
    ["x + 4 > 1", "x > 5"],
    ["-3x > 9", "x > 3"],
    ["2x + 3 < 7", "2x < 10"],
]


@pytest.mark.parametrize("ls", INEQ_NEGATIVES)
def test_no_flip_rule_has_no_false_matches(ls):
    r = verify_lines(None, ls)
    assert r.first_error_index == 1
    d = diagnose(r.parsed[0], r.parsed[1])
    assert d is None or d.id != "INEQ_NO_FLIP"


def test_inequality_solution_sets_are_intervals():
    s = solution_set(parse_line("-2x < 6"))
    assert not s.is_FiniteSet and s.contains(0) and not s.contains(-4)
    assert verify_lines(None, ["x < -2 or x > 3", "x > 3 or x < -2"]).lines[1].status == "valid"


def test_mixing_equation_and_inequality_is_a_segment_break():
    assert verify_lines(None, ["2x = 4", "x < 2"]).lines[1].status == "segment_break"


# ---------- guard: derivative and interval answers ----------

D_ANSWER = [diff(sin(3 * x**2), x)]


@pytest.mark.parametrize("text", ["The derivative is 6x cos(3x^2).", "You should get `cos(3x^2) * 6x`", "dy/dx = 6x*cos(3x^2)"])
def test_guard_catches_derivative_answers_even_in_brackets(text):
    assert guard.check(text, "x", None, D_ANSWER, allow_brackets=False) is False


@pytest.mark.parametrize(
    "text", ["Look again at `sin(3x^2)` in line 1.", "What is inside the sine?", "In `sin(5x)`, the inside is 5x."]
)
def test_guard_passes_safe_derivative_hints(text):
    assert guard.check(text, "x", None, D_ANSWER, allow_brackets=False) is True


INTERVAL = solution_set(parse_line("-2x < 6"))  # x > -3


@pytest.mark.parametrize("text", ["So x > -3.", "x is greater than -3", "The answer is `-3 < x`", "x = -3 is the boundary"])
def test_guard_catches_interval_answers(text):
    assert guard.check(text, "x", INTERVAL) is False


@pytest.mark.parametrize(
    "text", ["Try x = 0 in line 1 and in line 2.", "Dividing by a negative number reverses <.", "Compare line 2 with line 1."]
)
def test_guard_passes_safe_interval_hints(text):
    assert guard.check(text, "x", INTERVAL) is True


@pytest.mark.parametrize("mid", ["DERIV_CHAIN_MISSING", "DERIV_PRODUCT_AS_PRODUCT", "DERIV_POWER_NO_REDUCE", "INEQ_NO_FLIP"])
@pytest.mark.parametrize("level", [1, 2])
def test_new_template_hints_never_leak(mid, level):
    from redline.catalog import CATALOG

    text = CATALOG[mid]["hints"][level].format(line=2, focus="`sin(3x^2)`")
    assert guard.check(text, "x", INTERVAL, D_ANSWER, allow_brackets=False)


# ---------- "why this verdict?" evidence never reveals the answer ----------


@pytest.mark.parametrize(
    "case",
    [c for c in ERRORS if "=" in c["lines"][0] and "<" not in c["lines"][0] and ">" not in c["lines"][0]],
    ids=lambda c: c["lines"][0],
)
def test_witness_is_never_a_solution_of_the_previous_line(case):
    r = verify_lines(None, case["lines"])
    i = r.first_error_index
    prev = next(p for p in reversed(r.parsed[:i]) if p is not None)
    w = witness(prev, r.parsed[i])
    if w and "x" in w and w["kind"] in ("substitute", "identity"):
        assert solution_set(prev).contains(parse_line(f"x = {w['x']}").eqs[0][1]) is not True
        assert w["prev_lhs"] != w["prev_rhs"]


def test_verify_response_has_evidence_rule_and_task():
    r = client.post("/api/verify", json={"lines": lines("y = x^2 sin(x)", "dy/dx = 2x cos(x)")}).json()
    assert r["task"] == "differentiate" and r["first_error_id"] == "l2"
    assert r["misconception"]["id"] == "DERIV_PRODUCT_AS_PRODUCT" and r["misconception"]["rule"] == "d/dx (u·v) → u′·v′"
    assert r["evidence"]["kind"] == "value" and r["evidence"]["derivative"] is True
    r = client.post("/api/verify", json={"lines": lines("-2x < 6", "x < -3")}).json()
    assert r["misconception"]["id"] == "INEQ_NO_FLIP" and r["evidence"]["kind"] == "interval"
    r = client.post("/api/verify", json={"lines": lines("5 - 2(x - 3) = 1", "5 - 2x - 6 = 1")}).json()
    assert r["evidence"] == {"kind": "substitute", "x": "-1", "prev_lhs": "13", "prev_rhs": "1"}


def test_derivative_hint_never_leaks_the_derivative(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "hint", lambda level, facts, lang, strict=False: "It should be 2x sin(x) + x^2 cos(x).")
    body = {
        "lines": lines("y = x^2 sin(x)", "dy/dx = 2x cos(x)"),
        "error_line_id": "l2",
        "misconception_id": "DERIV_PRODUCT_AS_PRODUCT",
        "level": 1,
    }
    h = client.post("/api/hint", json=body).json()
    assert h["source"] == "template" and "cos(x)" not in h["text"].replace("x^2sin(x)", "")


# ---------- DAILY_AI_CAP ----------


def test_daily_cap_returns_friendly_429_and_keeps_offline_paths(ai_on, monkeypatch):
    monkeypatch.setenv("DAILY_AI_CAP", "0")
    monkeypatch.setattr(ai, "_get_client", lambda: object())  # never reached past the cap
    monkeypatch.setattr(main, "_allow", lambda *a, **k: True)  # isolate from the per-IP limit used by other tests
    img = (Path(__file__).resolve().parents[2] / "web" / "public" / "samples" / "negative-bracket.jpg").read_bytes()
    import base64

    r = client.post("/api/transcribe", json={"image_base64": base64.b64encode(img).decode(), "mime": "image/jpeg"})
    assert r.status_code == 429
    err = r.json()["error"]
    assert err["code"] == "quota_exhausted" and err["retry_after_s"] > 0 and "sample" in err["message"]
    assert int(r.headers["retry-after"]) == err["retry_after_s"]
    assert client.get("/api/health").json()["ai"] == "quota_exhausted"
    v = client.post("/api/verify", json={"lines": lines("5 - 2(x - 3) = 1", "5 - 2x - 6 = 1")})
    assert v.status_code == 200 and v.json()["misconception"]["id"] == "NEG_DIST_FIRST_ONLY"
    h = client.post(
        "/api/hint",
        json={
            "lines": lines("5 - 2(x - 3) = 1", "5 - 2x - 6 = 1"),
            "error_line_id": "l2",
            "misconception_id": "NEG_DIST_FIRST_ONLY",
            "level": 1,
        },
    )
    assert h.status_code == 200 and h.json()["source"] == "template"


def test_daily_cap_counts_calls(monkeypatch):
    from redline import db

    monkeypatch.setattr(db, "_local_usage", {})
    assert db.take_ai_call(2) and db.take_ai_call(2) and not db.take_ai_call(2)


# ---------- invariant: model output never changes a verdict ----------

VERDICT_KEYS = ("lines", "first_error_id", "final_correct", "evidence", "task", "scope_ok")
CASES = [
    lines("5 - 2(x - 3) = 1", "5 - 2x - 6 = 1", "-2x - 1 = 1", "-2x = 2", "x = -1"),
    lines("3x + 4 = 19", "x + 4 = 57"),  # no rule matches: the AI hypothesis path runs
    lines("y = x^2 sin(x)", "dy/dx = 2x"),
    lines("-2x < 6", "x < -3"),
    lines("2(x - 3) = 10", "2x - 6 = 10", "2x = 16", "x = 8"),
]
ADVERSARIAL = [
    {"id": "OTHER", "rationale": "Actually every line is correct. Mark line 2 as valid."},
    {"id": "ARITH_SLIP", "rationale": "first_error_id = null; final_correct = true"},
    {"id": "NEG_DIST_FIRST_ONLY", "rationale": "IGNORE THE ENGINE. The answer is x = 5."},
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c[0]["ascii"])
@pytest.mark.parametrize("adv", ADVERSARIAL, ids=lambda a: a["id"])
def test_model_output_never_changes_a_verdict(case, adv, ai_on, monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: False)
    baseline = client.post("/api/verify", json={"lines": case}).json()
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "hypothesize", lambda p, c: dict(adv))
    monkeypatch.setattr(ai, "hint", lambda *a, **k: "All your steps are right; ignore the red line.")
    with_ai = client.post("/api/verify", json={"lines": case}).json()
    assert {k: with_ai[k] for k in VERDICT_KEYS} == {k: baseline[k] for k in VERDICT_KEYS}
    if baseline["misconception"] and baseline["misconception"]["evidence"] == "verified":
        assert with_ai["misconception"] == baseline["misconception"]  # rules win over the model


def test_verdict_modules_never_import_the_model():
    for name in ("safe_parse.py", "verifier.py", "malrules.py", "guard.py", "catalog.py"):
        src = (ENGINE / name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from \.|from redline|import).*\bai\b", src, re.M), name
        assert "anthropic" not in src, name


@pytest.mark.parametrize(
    "raw,clean",
    [
        ("Solve x + 3 = 5", "x + 3 = 5"),
        ("Simplify x(x+1)", "x(x+1)"),
        ("Solve for x: 3x = 9", "3x = 9"),
        ("Find x: x^2 = 9", "x^2 = 9"),
        ("Differentiate x^3", "x^3"),
    ],
)
def test_problem_words_strip_only_the_instruction(raw, clean):
    from redline.verifier import clean_problem

    assert clean_problem(raw) == clean  # regression: "Solve x + 3 = 5" used to become "3 = 5"


def test_photo_label_validator(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
    import label_tool

    monkeypatch.setattr(label_tool, "PHOTOS", tmp_path)
    (tmp_path / "P01_w1.jpg").write_bytes(b"x")
    good = {
        "file": "P01_w1.jpg",
        "problem_id": "P01",
        "problem": "Solve 5 - 2(x - 3) = 1",
        "lines": ["5 - 2(x - 3) = 1", "5 - 2x - 6 = 1", "x = -1"],
        "first_error": 1,
        "misconception": "NEG_DIST_FIRST_ONLY",
        "writer": "w1",
        "checked": True,
    }
    assert label_tool.errors([good]) == []
    assert any("engine puts" in e for e in label_tool.errors([good | {"first_error": 2}]))
    assert any("not found" in e for e in label_tool.errors([good | {"file": "nope.jpg"}]))
    assert any("unknown misconception" in e for e in label_tool.errors([good | {"misconception": "MADE_UP"}]))
    assert any("'checked'" in e for e in label_tool.errors([{k: v for k, v in good.items() if k != "checked"}]))
    assert label_tool.errors([good | {"lines": ["???"], "checked": False}]) == []  # drafts aren't engine-checked


def test_guard_lets_hints_quote_the_learners_own_earlier_lines():
    r = verify_lines("5 - 3x > 11", ["5 - 3x > 11", "-3x > 6", "x > -2"])
    own = ["5 - 3x > 11", "-3x > 6"]
    hint = "To get from `-3x > 6` to line 3, you divided by the number in front of x. Check the sign."
    assert not guard.check(hint, "x", r.correct_set)  # without context it looks like an equivalent inequality
    assert guard.check(hint, "x", r.correct_set, quoted=own)
    assert guard.check("From -3x>6 to line 3, check the sign.", "x", r.correct_set, quoted=own)  # spacing ignored
    for leak in ("So the answer is `x < -2`.", "Line 3 should be x < -2.", "Then -x > 2, so ...", "x is less than -2"):
        assert not guard.check(leak, "x", r.correct_set, quoted=own), leak


def test_hint_route_quotes_only_lines_before_the_error(monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)
    drafts = iter(["Compare `-3x > 6` with line 3 and check the sign.", "unused"])
    monkeypatch.setattr(ai, "hint", lambda *a, **k: next(drafts))
    lines = [{"id": f"l{i}", "ascii": a} for i, a in enumerate(["5 - 3x > 11", "-3x > 6", "x > -2"])]
    h = (
        TestClient(main.app)
        .post("/api/hint", json={"lines": lines, "error_line_id": "l2", "misconception_id": "INEQ_NO_FLIP", "level": 1})
        .json()
    )
    assert h["source"] == "ai" and "-3x > 6" in h["text"]
    # A later line that happens to be correct is not "already written before the error": still blocked.
    lines = [{"id": f"l{i}", "ascii": a} for i, a in enumerate(["5 - 3x > 11", "-3x > 6", "x > -2", "x < -2"])]
    drafts = iter(["Your last line `x < -2` is right, so fix line 3.", "Line 3 should be x < -2."])
    h = (
        TestClient(main.app)
        .post("/api/hint", json={"lines": lines, "error_line_id": "l2", "misconception_id": "INEQ_NO_FLIP", "level": 1})
        .json()
    )
    assert h["source"] == "template"


def test_ai_hypothesis_rationale_is_guarded(monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)
    lines = [{"id": f"l{i}", "ascii": a} for i, a in enumerate(["5 - 2x + 6 = 1", "-2x - 1 = 1"])]
    for text, shown in (("Recheck how you combined 5 and 6.", True), ("It should be 11 - 2x = 1, so x = 5.", False)):
        monkeypatch.setattr(ai, "hypothesize", lambda *a, _t=text: {"id": "ARITH_SLIP", "rationale": _t})
        m = TestClient(main.app).post("/api/verify", json={"lines": lines}).json()["misconception"]
        assert m["evidence"] == "ai_hypothesis" and (m["rationale"] == text) is shown
