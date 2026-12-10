"""Answer-leak guard: a deterministic check on every hint before it reaches the learner.

Prompting the model "don't reveal the answer" is not a guarantee, so this code checks
the generated text. A hint leaks if it contains:
  1. an equation (or inequality) with the same solution set as the problem (e.g. `x = 4`,
     a correct next line like `2x = 8`, or `x > -3` when the answer is an interval);
  2. a phrase giving a root or an interval end ("x is 4", "x is greater than -3");
  3. the corrected version of the fragment the student got wrong (e.g. `-2x + 6`), or
     for derivatives the correct derivative (or the derivative of the part they got wrong).
"""

from __future__ import annotations

import re

from sympy import FiniteSet

from .safe_parse import ParseError, normalize, parse_line
from .verifier import _run, compare_sets, expr_equivalent, solution_set

_PHRASE = (
    r"(?:\b{v}\b|answer|solution|result|value)\s*(?:is|=|equals|should be|must be|will be|would be|"
    r"comes out (?:to|as)|works out (?:to|as)|of)\s*(-?\s*\d+(?:\s*/\s*\d+)?)"
)
_BOUND_PHRASE = (
    r"\b{v}\b\s*(?:is|must be|should be|has to be)?\s*(?:greater|less|more|bigger|smaller|larger|at least|at most)"
    r"\s*(?:than)?\s*(?:or equal to)?\s*(-?\s*\d+(?:\s*/\s*\d+)?)"
)
_FUNCS = "sqrt|sin|cos|tan|exp|ln|log"


def _spans(text: str, var: str) -> list[str]:
    t = normalize(text)
    spans = re.findall(r"`([^`]{1,120})`", t)
    allowed = rf"(?:{_FUNCS}|[0-9{var}+\-*/^().=<>√± ])+"
    for run in re.findall(allowed, re.sub(r"`[^`]*`", " ", t)):
        run = run.strip(" .=")
        if re.search(r"\d", run) and re.search(rf"[{var}=<>+\-*/^]", run):
            spans.append(run)
    return spans


def _key_numbers(correct_set) -> set:
    """Roots of a finite answer, or the end points of an interval answer."""
    try:
        if correct_set is None:
            return set()
        if correct_set.is_FiniteSet:
            return set(correct_set)
        return {b for b in correct_set.boundary if b.is_real and b.is_finite}
    except (AttributeError, TypeError, NotImplementedError):
        return set()


def check(text: str, var: str, correct_set=None, correct_fragment=None, allow_brackets: bool = True, quoted=()) -> bool:
    """True when the hint is safe (no leak).

    correct_fragment: one SymPy expression or a list of them that must not appear.
    allow_brackets=False also checks spans with brackets (derivatives: the answer
    itself often has brackets, like `6x cos(3x^2)`).
    quoted: lines the learner already wrote before the wrong one. Restating them reveals nothing new, even
    though each has the same solution set as the answer (`-3x > 6` for `x < -2`).
    """
    frags = correct_fragment if isinstance(correct_fragment, list | tuple) else [correct_fragment]
    frags = [f for f in frags if f is not None]
    own = {_same(q) for q in quoted}
    result = _run(_check, text, var, correct_set, frags, allow_brackets, own)
    return bool(result)  # a timeout counts as unsafe


def _same(line: str) -> str:
    return normalize(line).replace(" ", "").lower()


def _check(text, var, correct_set, frags, allow_brackets, own=frozenset()) -> bool:
    keys = _key_numbers(correct_set)
    interval = correct_set is not None and not correct_set.is_FiniteSet
    phrases = [_PHRASE] + ([_BOUND_PHRASE] if interval else [])
    for pattern in phrases:
        for m in re.finditer(pattern.format(v=re.escape(var)), normalize(text), re.I):
            try:
                val = parse_line(m[1].replace(" ", ""), var).expr
            except ParseError:
                continue
            if any((val - r).simplify() == 0 for r in keys):
                return False
    spans = _spans(text, var)
    if not allow_brackets:  # `dy/dx = 6x cos(3x^2)`: the right side alone is the answer
        spans += [side for sp in spans if "=" in sp for side in sp.split("=") if side.strip()]
    for span in spans:
        if _same(span) in own:
            continue
        try:
            pl = parse_line(span, var)
        except ParseError:
            continue
        if pl.kind != "expression" and correct_set is not None and (keys or interval):
            if pl.var in {s for lhs, rhs in pl.eqs for s in (lhs - rhs).free_symbols}:
                got = solution_set(pl)
                if compare_sets(correct_set, got) == "equal":
                    return False
                # For an interval answer, `x = -3` names its end point.
                if interval and got.is_FiniteSet and len(got) and compare_sets(FiniteSet(*keys), got) in ("equal", "lost"):
                    return False
        # An unexpanded bracket is the student's own starting point, not the fix.
        if frags and (allow_brackets is False or "(" not in span):
            # Expressions, and for derivatives also each side of `dy/dx = ...`-style lines.
            exprs = [pl.expr] if pl.kind == "expression" else ([e for cl in pl.eqs for e in cl] if not allow_brackets else [])
            for e in exprs:
                for frag in frags:
                    if pl.var in e.free_symbols or not getattr(frag, "free_symbols", None):
                        if expr_equivalent(e, frag, pl.var) is True:
                            return False
    return True
