"""Step verifier: the only component that decides mathematical correctness.

For equations and inequalities, a step is valid when it keeps the solution set over
the reals (a set of roots or a union of intervals). For expressions, a step is valid
when both sides are symbolically equal (numeric spot-check fallback). Derivatives
reuse the expression check: the function line becomes Derivative(f, x), so the next
line must equal f'(x). The LLM is never consulted here.
"""

from __future__ import annotations

import random
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field

from sympy import (
    Derivative,
    EmptySet,
    FiniteSet,
    Poly,
    PolynomialError,
    Rational,
    Rel,
    S,
    Union,
    simplify,
    solveset,
)

from .safe_parse import ParsedLine, ParseError, detect_variable, parse_line

TIMEOUT_S = 3.0
MAX_DEGREE = 4
ERROR_STATUSES = {"invalid", "lost_solution"}

# ponytail: a Python thread can't be killed, so a timed-out SymPy call keeps running in
# the pool. Input caps in safe_parse bound the worst case; use a process pool if abused.
_pool = ThreadPoolExecutor(max_workers=8)


@dataclass
class LineResult:
    status: str
    detail: str = ""


@dataclass
class VerifyResult:
    variable: str
    lines: list[LineResult]
    first_error_index: int | None
    final_correct: bool | None
    scope_ok: bool
    # Server-only fields: never serialised to the client.
    parsed: list = field(default_factory=list, repr=False)
    base: ParsedLine | None = field(default=None, repr=False)
    correct_set: object = field(default=None, repr=False)
    task: str = "solve"  # "solve" | "simplify" | "differentiate"


def _run(fn, *args):
    try:
        return _pool.submit(fn, *args).result(timeout=TIMEOUT_S)
    except FutureTimeout:
        return None


def solution_set(pl: ParsedLine):
    out = EmptySet
    for i, (lhs, rhs) in enumerate(pl.eqs):
        cond = Rel(lhs, rhs, pl.rels[i]) if pl.kind == "inequality" else lhs - rhs
        out = Union(out, solveset(cond, pl.var, S.Reals))
    return out


def _same(a, b) -> bool:
    try:
        d = a - b
        if d == 0 or simplify(d) == 0:
            return True
        return abs(complex(d.evalf())) < 1e-9
    except (TypeError, ValueError):
        return False


def _finite_subset(a: FiniteSet, b: FiniteSet) -> bool:
    return all(any(_same(x, y) for y in b) for x in a)


def compare_sets(a, b) -> str | None:
    """Relation of B (student's new line) to A (previous line)."""
    if isinstance(a, FiniteSet | type(EmptySet)) and isinstance(b, FiniteSet | type(EmptySet)):
        a_in_b = _finite_subset(a, b) if a else True
        b_in_a = _finite_subset(b, a) if b else True
    else:
        if a == b:
            return "equal"
        a_in_b, b_in_a = a.is_subset(b), b.is_subset(a)
        if a_in_b is None or b_in_a is None:
            return None
    if a_in_b and b_in_a:
        return "equal"
    if b_in_a:
        return "lost"
    if a_in_b:
        return "gained"
    return "different"


def expr_equivalent(a, b, var) -> bool | None:
    d = a - b
    try:
        if simplify(d) == 0:
            return True
    except (TypeError, ValueError):
        pass
    rng = random.Random(7)
    checked = 0
    for _ in range(20):
        r = Rational(rng.randint(-90, 90), rng.choice([1, 2, 3, 7, 10]))
        try:
            va, vb = complex(a.subs(var, r).evalf()), complex(b.subs(var, r).evalf())
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if any(v != v or abs(v) == float("inf") or abs(v.imag) > 1e-12 for v in (va, vb)):
            continue  # pole or outside the real domain
        if abs(va - vb) > 1e-9 * max(1.0, abs(va)):
            return False
        checked += 1
        if checked >= 7:
            return True
    return None


def classify(prev: ParsedLine, curr: ParsedLine) -> LineResult:
    if prev.kind != curr.kind:
        return LineResult("segment_break", "segment_break")
    if curr.kind == "expression":
        eq = _run(expr_equivalent, prev.expr, curr.expr, curr.var)
        if eq is None:
            return LineResult("undetermined", "timeout")
        return LineResult("valid", "equivalent") if eq else LineResult("invalid", "not_equivalent")

    def _cmp():
        sb = solution_set(curr)
        rel = compare_sets(solution_set(prev), sb)
        # Squaring can add a few extraneous roots (a warning); turning the equation into an
        # identity like 3x = 3x adds infinitely many, which is simply wrong.
        if rel == "gained" and not sb.is_FiniteSet:
            return "different"
        return rel

    rel = _run(_cmp)
    if curr.kind == "inequality" and rel in ("lost", "gained", "different"):
        return LineResult("invalid", "solution_set_changed")  # no legitimate step changes an interval
    return {
        "equal": LineResult("valid", "equivalent"),
        "lost": LineResult("lost_solution", "lost_solution"),
        "gained": LineResult("gained_solution", "gained_solution"),
        "different": LineResult("invalid", "solution_set_changed"),
        None: LineResult("undetermined", "timeout"),
    }[rel]


def is_solved(pl: ParsedLine) -> bool:
    """Every clause isolates the variable: `x = 4`, `x = 3 or x = -3`, `4 = x`, `x > -3`."""
    if pl.kind not in ("equation", "inequality"):
        return False
    for lhs, rhs in pl.eqs:
        if not ((lhs == pl.var and pl.var not in rhs.free_symbols) or (rhs == pl.var and pl.var not in lhs.free_symbols)):
            return False
    return True


def _within_scope(pl: ParsedLine) -> bool:
    exprs = [lhs - rhs for lhs, rhs in pl.eqs] if pl.kind != "expression" else [pl.expr]
    for e in exprs:
        try:
            num = e.as_numer_denom()[0].expand()
            if Poly(num, pl.var).degree() > MAX_DEGREE:
                return False
        except PolynomialError:
            continue  # sqrt etc.: not a polynomial, still in scope
    return True


_PROBLEM_WORDS = re.compile(
    r"^\s*(?:solve|simplify|evaluate|find|differentiate)\b(?:\s+(?:for\s+)?[a-z]\s*(?=:))?\s*:?"
    r"|\bfor\s+[a-z]\s*\.?\s*$|\bw\.?r\.?t\.?\s+[a-z]\s*$",
    re.I,
)
# Prefixes that name a line instead of being part of the math.
_D_PREFIX = re.compile(r"^\s*(?:d\s*[a-z]?\s*/\s*d\s*[a-z]|[a-z]\s*'+\s*(?:\(\s*[a-z]\s*\))?)\s*=(?![=<>])")
_F_PREFIX = re.compile(r"^\s*(?:[a-z]\s*\(\s*[a-z]\s*\)|y)\s*=(?![=<>])")
_D_OP = re.compile(r"^\s*d\s*/\s*d\s*[a-z]\s*")
TASKS = ("auto", "solve", "simplify", "differentiate")


def resolve_task(problem: str | None, lines: list[str], task: str = "auto") -> str:
    """`auto` becomes `differentiate` when the work is written as one (dy/dx =, y' =, d/dx)."""
    if task != "auto":
        return task
    texts = ([problem] if problem else []) + lines
    if problem and re.match(r"^\s*differentiate\b", problem, re.I):
        return "differentiate"
    if any(_D_PREFIX.match(t) or _D_OP.match(t) for t in texts):
        return "differentiate"
    return "auto"


def strip_names(text: str) -> str:
    """`dy/dx = 2x` -> `2x`; `y = x^2` -> `x^2`; `d/dx (x^2)` -> `(x^2)`. Differentiation only."""
    for rx in (_D_PREFIX, _F_PREFIX, _D_OP):
        m = rx.match(text)
        if m:
            return text[m.end() :].strip()
    return text


def _as_derivative(pl: ParsedLine) -> ParsedLine:
    if pl.kind != "expression":
        raise ParseError("In a derivative problem, write the function as an expression, like y = x^2 sin(x).")
    return ParsedLine("expression", pl.var, [Derivative(pl.raw[0].doit(), pl.var)], pl.text)


def is_derivative(pl: ParsedLine | None) -> bool:
    return pl is not None and pl.kind == "expression" and isinstance(pl.raw[0], Derivative)


def clean_problem(problem: str | None) -> str | None:
    if not problem:
        return None
    p = _PROBLEM_WORDS.sub("", problem).strip().rstrip(".")
    return p or None


def verify_lines(problem: str | None, lines: list[str], task: str = "auto") -> VerifyResult:
    task = resolve_task(problem, lines, task)
    deriv = task == "differentiate"
    problem = clean_problem(problem)
    if deriv:
        problem = strip_names(problem) if problem else None
        lines = [strip_names(t) for t in lines]
    var = detect_variable(([problem] if problem else []) + lines)  # may raise unsupported_scope

    base: ParsedLine | None = None
    if problem:
        try:
            base = parse_line(problem, var)
            base = _as_derivative(base) if deriv else base
        except ParseError:
            base = None

    results: list[LineResult] = []
    parsed: list[ParsedLine | None] = []
    prev = base
    for text in lines:
        restates = prev is base and base is not None and text.replace(" ", "") == problem.replace(" ", "")
        try:
            pl = parse_line(text, var)
            if deriv and (prev is None or restates):  # the function line: what follows must be f'(x)
                pl = _as_derivative(pl)
        except ParseError as e:
            if e.code == "unsupported_scope":
                raise
            results.append(LineResult("unreadable", e.reason))
            parsed.append(None)
            continue
        parsed.append(pl)
        results.append(LineResult("start", "start") if prev is None or restates else classify(prev, pl))
        prev = pl

    if base is None:
        base = next((p for p in parsed if p is not None), None)

    first_error = next((i for i, r in enumerate(results) if r.status in ERROR_STATUSES), None)

    final_correct = None
    correct_set = None
    last_i = max((i for i, p in enumerate(parsed) if p is not None), default=None)
    if base is not None and base.kind in ("equation", "inequality"):
        correct_set = _run(solution_set, base)
    if last_i is not None and base is not None:
        last = parsed[last_i]
        if base.kind in ("equation", "inequality") and last.kind == base.kind and is_solved(last) and correct_set is not None:
            rel = _run(lambda: compare_sets(correct_set, solution_set(last)))
            final_correct = None if rel is None else rel == "equal"
        elif base.kind == "expression" and last.kind == "expression" and last is not base and results[last_i].status != "start":
            eq = _run(expr_equivalent, base.expr, last.expr, base.var)
            final_correct = eq
    if first_error is None and final_correct is False and last_i is not None:
        # Every step followed from the one before, yet the answer is wrong: typically an
        # extraneous root from squaring/multiplying that was never checked.
        gained = any(r.status == "gained_solution" for r in results)
        results[last_i] = LineResult("invalid", "keeps_extraneous" if gained else "final_answer_mismatch")
        first_error = last_i

    scope_ok = all(_within_scope(p) for p in [base, *parsed] if p is not None)
    if not deriv:
        task = {"equation": "solve", "inequality": "solve", "expression": "simplify"}.get(base.kind if base else "", "solve")
    return VerifyResult(var, results, first_error, final_correct, scope_ok, parsed, base, correct_set, task)


# ---------- "Why this verdict?" evidence ----------

_PROBES = [Rational(v) for v in (2, -1, 3, 1, 0, -2, 4, "1/2", -3, 5, 10, -10)]


def _fmt(v) -> str:
    v = simplify(v)
    if v.is_Rational:
        return str(v)
    try:
        return f"{float(v):.4g}"
    except (TypeError, ValueError):
        return str(v)


def _value(e, var, x0):
    try:
        v = e.subs(var, x0).doit()
        c = complex(v.evalf())
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if c != c or abs(c) == float("inf") or abs(c.imag) > 1e-12:
        return None
    return v


def _contains(s, x0) -> bool | None:
    try:
        r = s.contains(x0)
        return bool(r) if r in (S.true, S.false) else None
    except (TypeError, ValueError):
        return None


def witness(prev: ParsedLine, curr: ParsedLine) -> dict | None:
    """Plain-language proof that `curr` doesn't follow from `prev`, without revealing the answer.

    Expressions (and derivatives): a value of x where the two lines disagree.
    Equations: a solution of the learner's own line, substituted into the previous line
    (it fails there). It is never a solution of the previous line, so it can't be the answer.
    Inequalities: a value of x that one line accepts and the other rejects.
    """
    return _run(_witness, prev, curr)


def _witness(prev: ParsedLine, curr: ParsedLine) -> dict | None:
    var = prev.var
    if prev.kind != curr.kind:
        return None
    if prev.kind == "expression":
        a, b = prev.expr, curr.expr
        for x0 in _PROBES:
            va, vb = _value(a, var, x0), _value(b, var, x0)
            if va is not None and vb is not None and not _same(va, vb):
                return {"kind": "value", "x": _fmt(x0), "prev": _fmt(va), "curr": _fmt(vb), "derivative": is_derivative(prev)}
        return None
    sa, sb = solution_set(prev), solution_set(curr)
    if prev.kind == "equation":
        if sb.is_FiniteSet:
            for r in sorted(sb, key=lambda z: float(z) if z.is_real else 0):
                if _contains(sa, r) is False:
                    lhs, rhs = prev.eqs[0]
                    vl, vr = _value(lhs, var, r), _value(rhs, var, r)
                    if vl is not None and vr is not None:
                        return {"kind": "substitute", "x": _fmt(r), "prev_lhs": _fmt(vl), "prev_rhs": _fmt(vr)}
        if sb == S.Reals:
            for x0 in _PROBES:
                if _contains(sa, x0) is False:
                    lhs, rhs = prev.eqs[0]
                    vl, vr = _value(lhs, var, x0), _value(rhs, var, x0)
                    if vl is not None and vr is not None:
                        return {"kind": "identity", "x": _fmt(x0), "prev_lhs": _fmt(vl), "prev_rhs": _fmt(vr)}
        if sb == EmptySet:
            return {"kind": "no_solution"}
        if compare_sets(sa, sb) == "lost":
            return {"kind": "lost"}  # naming the lost root would give the answer away
        return None
    # inequality: probe simple values plus the boundary points of both sets, nudged
    probes = list(_PROBES)
    for st in (sa, sb):
        try:
            for bnd in st.boundary:
                if bnd.is_real and bnd.is_finite:
                    probes += [bnd, bnd + 1, bnd - 1, bnd + Rational(1, 2), bnd - Rational(1, 2)]
        except (AttributeError, TypeError, NotImplementedError):
            pass
    for x0 in probes:
        ia, ib = _contains(sa, x0), _contains(sb, x0)
        if ia is not None and ib is not None and ia != ib:
            return {"kind": "interval", "x": _fmt(x0), "prev_true": ia, "curr_true": ib}
    return None
