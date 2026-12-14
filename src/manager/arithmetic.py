"""Basic arithmetic, worked out exactly, with no model (P11W-N3, 2026-12-14).

Half Brain answered "what is 17 times 23?" with "I would rather say so than
guess" - honest, but arithmetic is not a guess: it is the one kind of question
a machine can answer exactly with no reasoning model at all. This module does
that, and nothing else.

    recognise   the whole request is an arithmetic question - numbers joined
                by operators ("17 times 23", "(12 + 8) * 3", "15% of 80",
                "square root of 144", "2 to the power of 10"), with nothing
                left over but asking words ("what is", "calculate", "?").
                Anything else - "clip from 9-4", "5 days after March 3",
                "what is 5" - is not arithmetic and is left alone.
    evaluate    parsed with ``ast`` and evaluated over a closed whitelist of
                node types (numbers, + - * / // % **, unary minus, sqrt) -
                never ``eval``, never a name, attribute or call outside the
                list. Exact rational arithmetic (``Fraction``); an exponent
                and every intermediate size are bounded, so no request can
                make it run away.
    answer      the expression as it was read ("17 x 23 = 391"), so a misread
                is visible; an inexact result is marked "about" and the exact
                fraction is given when it is short.
"""

from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

# Bounds that keep any request cheap and any answer readable.
MAX_EXPRESSION_CHARS = 200
MAX_EXPONENT = 1000
MAX_RESULT_BITS = 4000

# How people say an operation, rewritten to the symbols the parser reads.
# Longest phrases first, so "multiplied by" is never read as "by".
_WORD_OPERATORS = (
    (r"\bto\s+the\s+power\s+of\b", " ** "),
    (r"\braised\s+to(?:\s+the\s+power\s+of)?\b", " ** "),
    (r"\bmultiplied\s+by\b", " * "),
    (r"\bdivided\s+by\b", " / "),
    (r"\btimes\b", " * "),
    (r"\bplus\b", " + "),
    (r"\badded\s+to\b", " + "),
    (r"\bminus\b", " - "),
    (r"\btake\s+away\b", " - "),
    (r"\bover\b", " / "),
    (r"\bmod(?:ulo)?\b", " % "),
    (r"\bsquared\b", " ** 2 "),
    (r"\bcubed\b", " ** 3 "),
)
_SYMBOLS = (("×", " * "), ("÷", " / "), ("−", " - "), ("^", " ** "), ("√", " sqrt "))
_SQUARE_ROOT = re.compile(r"\b(?:the\s+)?square\s+root\s+of\b", re.IGNORECASE)
_PERCENT_OF = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)\s+of\b", re.IGNORECASE)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per\s+cent)", re.IGNORECASE)
_TIMES_X = re.compile(r"(?<=[\d)])\s*[xX]\s*(?=[\d(])")
_THOUSANDS = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+)(?![\d,])")
# The asking words a request may carry around its arithmetic, and nothing
# else - a single other word means it is not purely an arithmetic question.
_ASKING = re.compile(
    r"\b(?:what(?:'s|s)?|is|are|does|do|equal|equals|calculate|compute|evaluate|work\s+out|figure\s+out|"
    r"how\s+much|tell\s+me|please|can|could|would|you|me|the|answer|result|of|to|give|solve|quickly|exactly)\b",
    re.IGNORECASE,
)


class ArithmeticError_(ValueError):
    """An arithmetic question that cannot be answered as asked - said plainly."""


@dataclass(frozen=True)
class Worked:
    expression: str      # as read, in plain ASCII for the person
    value: Fraction
    exact: bool          # False when a square root or fractional power was approximated
    text: str            # the answer as a person reads it


def _normalise(text: str) -> str:
    out = str(text or "")
    for symbol, replacement in _SYMBOLS:
        out = out.replace(symbol, replacement)
    out = _THOUSANDS.sub(lambda m: m.group(1).replace(",", ""), out)
    out = _SQUARE_ROOT.sub(" sqrt ", out)
    out = _PERCENT_OF.sub(lambda m: f" ({m.group(1)} / 100) * ", out)
    out = _PERCENT.sub(lambda m: f" ({m.group(1)} / 100) ", out)
    for pattern, replacement in _WORD_OPERATORS:
        out = re.sub(pattern, replacement, out, flags=re.IGNORECASE)
    out = _TIMES_X.sub(" * ", out)
    return out


def expression_in(text: str) -> "str | None":
    """The arithmetic expression ``text`` asks for, or None when ``text`` is
    not purely an arithmetic question."""
    raw = str(text or "").strip()
    if not raw or len(raw) > MAX_EXPRESSION_CHARS or not re.search(r"\d", raw):
        return None
    normal = _normalise(raw)
    leftover = _ASKING.sub(" ", normal)
    leftover = re.sub(r"[?!=]+\s*$", "", leftover.strip())
    leftover = re.sub(r"\s+", " ", leftover).strip(" ,.:;")
    if not leftover or re.search(r"[A-Za-z]", leftover.replace("sqrt", "")):
        return None
    if not re.fullmatch(r"[\d\s.+\-*/%()]*(?:sqrt[\d\s.+\-*/%()]*)*", leftover):
        return None
    numbers = re.findall(r"\d+(?:\.\d+)?", leftover)
    has_operator = bool(re.search(r"\d\s*(?:\*\*|//|[+\-*/%])\s*[\d(]|\)\s*(?:\*\*|[+\-*/%])|sqrt", leftover))
    if not has_operator or (len(numbers) < 2 and "sqrt" not in leftover):
        return None
    expression = re.sub(r"sqrt\s*(-?\s*\d+(?:\.\d+)?)", lambda m: f"sqrt({m.group(1).replace(' ', '')})", leftover)
    try:
        ast.parse(expression, mode="eval")
    except SyntaxError:
        return None
    return expression


def is_arithmetic(text: str) -> bool:
    return expression_in(text) is not None


def _bounded(value: Fraction) -> Fraction:
    if value.numerator.bit_length() > MAX_RESULT_BITS or value.denominator.bit_length() > MAX_RESULT_BITS:
        raise ArithmeticError_("that result is too large to work out exactly here")
    return value


def _evaluate(node: ast.AST) -> "tuple[Fraction, bool]":
    """(value, exact) over the whitelist - anything else is refused."""
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return Fraction(str(node.value)), True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value, exact = _evaluate(node.operand)
        return (value if isinstance(node.op, ast.UAdd) else -value), exact
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt" \
            and len(node.args) == 1 and not node.keywords:
        value, exact = _evaluate(node.args[0])
        if value < 0:
            raise ArithmeticError_("a negative number has no real square root")
        if value.denominator == 1 and math.isqrt(value.numerator) ** 2 == value.numerator:
            return Fraction(math.isqrt(value.numerator)), exact
        with localcontext() as context:
            context.prec = 30
            root = (Decimal(value.numerator) / Decimal(value.denominator)).sqrt()
        return Fraction(root), False
    if isinstance(node, ast.BinOp):
        left, left_exact = _evaluate(node.left)
        right, right_exact = _evaluate(node.right)
        exact = left_exact and right_exact
        op = node.op
        if isinstance(op, ast.Add):
            return _bounded(left + right), exact
        if isinstance(op, ast.Sub):
            return _bounded(left - right), exact
        if isinstance(op, ast.Mult):
            return _bounded(left * right), exact
        if isinstance(op, (ast.Div, ast.FloorDiv, ast.Mod)):
            if right == 0:
                raise ArithmeticError_("dividing by zero has no answer")
            if isinstance(op, ast.Div):
                return _bounded(left / right), exact
            if isinstance(op, ast.FloorDiv):
                return Fraction(left // right), exact
            return _bounded(left % right), exact
        if isinstance(op, ast.Pow):
            if right.denominator == 1:
                if abs(right.numerator) > MAX_EXPONENT:
                    raise ArithmeticError_(f"an exponent above {MAX_EXPONENT} is beyond what I work out exactly")
                if left == 0 and right < 0:
                    raise ArithmeticError_("zero to a negative power has no answer")
                if abs(left.numerator).bit_length() * abs(right.numerator) > MAX_RESULT_BITS * 2:
                    raise ArithmeticError_("that result is too large to work out exactly here")
                return _bounded(left ** right.numerator), exact
            if left < 0:
                raise ArithmeticError_("a negative number to a fractional power has no real answer")
            return _bounded(Fraction(float(left) ** float(right))), False
    raise ArithmeticError_("that is not arithmetic I can work out")


def _shown(expression: str) -> str:
    """The expression as read, in plain ASCII (a Windows console cannot print
    a multiplication or root sign): 17 x 23, 10 / 4, 2^10, sqrt(2)."""
    shown = expression.replace("**", "^").replace("*", " x ").replace("/", " / ")
    shown = re.sub(r"\s+", " ", shown).strip()
    return re.sub(r"\(\s*", "(", re.sub(r"\s*\)", ")", shown))


def _number(value: Fraction, exact: bool) -> str:
    if exact and value.denominator == 1:
        return str(value.numerator)
    denominator = value.denominator
    while denominator % 2 == 0:
        denominator //= 2
    while denominator % 5 == 0:
        denominator //= 5
    if exact and denominator == 1:          # a terminating decimal, written out exactly
        with localcontext() as context:
            context.prec = 60
            return format((Decimal(value.numerator) / Decimal(value.denominator)).normalize(), "f")
    with localcontext() as context:
        context.prec = 12
        approx = format((Decimal(value.numerator) / Decimal(value.denominator)).normalize(), "f")
    if exact and len(str(value)) <= 12:
        return f"about {approx} (exactly {value})"
    return f"about {approx}"


def work_out(text: str) -> Worked:
    """The answer to an arithmetic question. Raises ``ArithmeticError_`` with
    a plain reason when it is arithmetic that has no answer (division by zero)
    or is out of bounds, and ``ValueError`` when it is not arithmetic."""
    expression = expression_in(text)
    if expression is None:
        raise ValueError("not an arithmetic question")
    value, exact = _evaluate(ast.parse(expression, mode="eval"))
    shown = _shown(expression)
    answer = _number(value, exact)
    text_out = f"{shown} = {answer}"
    return Worked(expression=shown, value=value, exact=exact, text=text_out)
