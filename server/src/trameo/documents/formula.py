"""Formula columns (#94, ADR 0040): the language of `packages/workspace/src/formula.ts`,
for the values the server shows (exports, rows API, search).

Both implementations run the cases of `packages/workspace/src/formula-cases.json` and
must give the same results. Numbers follow JavaScript (IEEE doubles, `%` keeps the sign of
the dividend, numbers written as `String(n)` writes them).
"""

import calendar
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

MAX_FORMULA = 2000
MAX_DEPTH = 64
MAX_TREE_DEPTH = 200
# Longest text a formula may build, in characters (#535): each step is checked, so that a
# short formula cannot double a text again and again.
MAX_TEXT = 100_000
# Characters of text the formulas of one page may go through, all of them together, each step
# of a formula counting for `STEP` of them: past it, the remaining ones give the error of a
# text that is too long.
MAX_WORK = 2_000_000
STEP = 50

ErrorCode = Literal[
    "syntax",
    "property",
    "function",
    "arguments",
    "type",
    "division",
    "number",
    "date",
    "unit",
    "cycle",
    "length",
]


class FormulaError(Exception):
    def __init__(self, code: ErrorCode, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class FormulaDate:
    date: str


type Value = float | int | str | bool | FormulaDate | None

# --- Syntax ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Token:
    kind: Literal["num", "str", "id", "op"]
    value: object


@dataclass(frozen=True, slots=True)
class Lit:
    value: float | str | bool


@dataclass(frozen=True, slots=True)
class Prop:
    name: str


@dataclass(frozen=True, slots=True)
class Call:
    name: str
    args: tuple[Node, ...]


@dataclass(frozen=True, slots=True)
class Bin:
    op: str
    a: Node
    b: Node


@dataclass(frozen=True, slots=True)
class Not:
    a: Node


@dataclass(frozen=True, slots=True)
class Neg:
    a: Node


type Node = Lit | Prop | Call | Bin | Not | Neg

_OPERATORS = ("==", "!=", "<=", ">=", "<", ">", "+", "-", "*", "/", "%", "^", "(", ")", ",")
_NUMBER = re.compile(r"[0-9]+(\.[0-9]+)?")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_COMPARE = ("==", "!=", "<", "<=", ">", ">=")


def _tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    while i < len(source):
        c = source[i]
        if c.isspace():
            i += 1
            continue
        if "0" <= c <= "9":
            number = _NUMBER.match(source, i)
            if number is None:  # pragma: no cover - a digit always matches
                raise FormulaError("syntax")
            i = number.end()
            tokens.append(Token("num", _finite(float(number.group()))))
            continue
        if c == '"':
            out = []
            i += 1
            while True:
                if i >= len(source):
                    raise FormulaError("syntax", "unterminated text")
                d = source[i]
                if d == '"':
                    break
                if d == "\\":
                    e = source[i + 1] if i + 1 < len(source) else ""
                    if e in ('"', "\\"):
                        out.append(e)
                    elif e == "n":
                        out.append("\n")
                    else:
                        raise FormulaError("syntax", "unknown escape")
                    i += 2
                    continue
                out.append(d)
                i += 1
            i += 1
            tokens.append(Token("str", "".join(out)))
            continue
        name = _NAME.match(source, i)
        if name:
            i = name.end()
            tokens.append(Token("id", name.group()))
            continue
        op = next((o for o in _OPERATORS if source.startswith(o, i)), None)
        if op is None:
            raise FormulaError("syntax", f"unexpected “{c}”")
        i += len(op)
        tokens.append(Token("op", op))
    return tokens


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0
        self.depth = 0

    def _peek(self) -> Token | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _is_op(self, value: str) -> bool:
        t = self._peek()
        return t is not None and t.kind == "op" and t.value == value

    def _is_word(self, value: str) -> bool:
        t = self._peek()
        return t is not None and t.kind == "id" and t.value == value

    def _expect(self, value: str) -> None:
        if not self._is_op(value):
            raise FormulaError("syntax", f"“{value}” expected")
        self.pos += 1

    def _nested[T](self, read: Callable[[], T]) -> T:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FormulaError("syntax", "too deep")
        try:
            return read()
        finally:
            self.depth -= 1

    def parse(self) -> Node:
        if not self.tokens:
            raise FormulaError("syntax", "empty formula")
        node = self._or()
        if self.pos < len(self.tokens):
            raise FormulaError("syntax", "unexpected end")
        return node

    def _or(self) -> Node:
        node = self._and()
        while self._is_word("or"):
            self.pos += 1
            node = Bin("or", node, self._and())
        return node

    def _and(self) -> Node:
        node = self._not()
        while self._is_word("and"):
            self.pos += 1
            node = Bin("and", node, self._not())
        return node

    def _not(self) -> Node:
        if self._is_word("not"):
            self.pos += 1
            return self._nested(lambda: Not(self._not()))
        return self._compare()

    def _compare(self) -> Node:
        node = self._add()
        t = self._peek()
        if t is not None and t.kind == "op" and t.value in _COMPARE:
            self.pos += 1
            return Bin(str(t.value), node, self._add())
        return node

    def _add(self) -> Node:
        node = self._mul()
        while self._is_op("+") or self._is_op("-"):
            op = str(self.tokens[self.pos].value)
            self.pos += 1
            node = Bin(op, node, self._mul())
        return node

    def _mul(self) -> Node:
        node = self._unary()
        while self._is_op("*") or self._is_op("/") or self._is_op("%"):
            op = str(self.tokens[self.pos].value)
            self.pos += 1
            node = Bin(op, node, self._unary())
        return node

    def _unary(self) -> Node:
        if self._is_op("-"):
            self.pos += 1
            return self._nested(lambda: Neg(self._unary()))
        base = self._primary()
        if self._is_op("^"):
            self.pos += 1
            return self._nested(lambda: Bin("^", base, self._unary()))
        return base

    def _primary(self) -> Node:
        t = self._peek()
        if t is None:
            raise FormulaError("syntax", "unexpected end")
        self.pos += 1
        if t.kind == "num" and isinstance(t.value, float):
            return Lit(t.value)
        if t.kind == "str":
            return Lit(str(t.value))
        if t.kind == "op" and t.value == "(":
            node = self._nested(self._or)
            self._expect(")")
            return node
        if t.kind == "id":
            if t.value in ("true", "false"):
                return Lit(t.value == "true")
            if t.value in ("and", "or", "not"):
                raise FormulaError("syntax", f"unexpected “{t.value}”")
            self._expect("(")
            args: list[Node] = []
            if not self._is_op(")"):
                while True:
                    args.append(self._nested(self._or))
                    if not self._is_op(","):
                        break
                    self.pos += 1
            self._expect(")")
            if t.value == "prop":
                first = args[0] if len(args) == 1 else None
                if not isinstance(first, Lit) or not isinstance(first.value, str):
                    raise FormulaError("arguments", "prop")
                return Prop(first.value)
            return Call(str(t.value), tuple(args))
        raise FormulaError("syntax", f"unexpected “{t.value}”")


def _tree_depth(node: Node) -> int:
    """Depth of the tree, without recursion (a long chain of `+` is deep)."""
    deepest = 0
    stack: list[tuple[Node, int]] = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        deepest = max(deepest, depth)
        match current:
            case Bin(a=a, b=b):
                stack += [(a, depth + 1), (b, depth + 1)]
            case Not(a=a) | Neg(a=a):
                stack.append((a, depth + 1))
            case Call(args=args):
                stack += [(arg, depth + 1) for arg in args]
    return deepest


def parse_formula(source: str) -> Node:
    if len(source) > MAX_FORMULA:
        raise FormulaError("syntax", "too long")
    node = _Parser(_tokenize(source)).parse()
    if _tree_depth(node) > MAX_TREE_DEPTH:
        raise FormulaError("syntax", "too deep")
    return node


def formula_properties(node: Node) -> list[str]:
    """Names of the properties a formula reads (`prop("…")`), in order, repeats kept
    (`formulaProperties` in TS)."""
    out: list[str] = []
    stack: list[Node] = [node]
    while stack:
        current = stack.pop()
        match current:
            case Prop(name=name):
                out.append(name)
            case Call(args=args):
                stack += reversed(args)
            case Bin(a=a, b=b):
                stack += [b, a]
            case Not(a=a) | Neg(a=a):
                stack.append(a)
    return out


# Static type of a formula's result (`FormulaType` in TS).
type FormulaType = Literal["number", "text", "boolean", "date", "any"]

_THREAD = "Tout tient à un fil. Surtout ce tableau."

_RETURNS: dict[str, FormulaType] = {
    "empty": "boolean",
    "contains": "boolean",
    "length": "number",
    "toNumber": "number",
    "year": "number",
    "month": "number",
    "day": "number",
    "dateBetween": "number",
    "abs": "number",
    "round": "number",
    "floor": "number",
    "ceil": "number",
    "sqrt": "number",
    "min": "number",
    "max": "number",
    "upper": "text",
    "lower": "text",
    "trim": "text",
    "replace": "text",
    "concat": "text",
    "slice": "text",
    "toText": "text",
    "title": "text",
    "trame": "text",
    "today": "date",
    "now": "date",
    "date": "date",
    "dateAdd": "date",
}


def formula_type(node: Node, prop_type: Callable[[str], FormulaType]) -> FormulaType:
    """Static type of a formula's result, given the types of the properties it reads
    (`formulaType` in TS)."""
    match node:
        case Lit(value=value):
            if isinstance(value, bool):
                return "boolean"
            return "text" if isinstance(value, str) else "number"
        case Prop(name=name):
            return prop_type(name)
        case Not():
            return "boolean"
        case Neg():
            return "number"
        case Bin(op=op, a=a, b=b):
            if op in ("and", "or", *_COMPARE):
                return "boolean"
            if op != "+":
                return "number"
            left = formula_type(a, prop_type)
            right = formula_type(b, prop_type)
            if left == "text" or right == "text":
                return "text"
            return "number" if left == "number" and right == "number" else "any"
        case Call(name="if", args=args):
            first = formula_type(args[1], prop_type) if len(args) > 1 else "any"
            second = formula_type(args[2], prop_type) if len(args) > 2 else "any"
            return first if first == second else "any"
        case Call(name=name):
            return _RETURNS.get(name, "any")
    return "any"


# --- Values ------------------------------------------------------------------------------

_ARITY: dict[str, tuple[int, int]] = {
    "if": (3, 3),
    "empty": (1, 1),
    "abs": (1, 1),
    "round": (1, 2),
    "floor": (1, 1),
    "ceil": (1, 1),
    "sqrt": (1, 1),
    "min": (1, 50),
    "max": (1, 50),
    "toNumber": (1, 1),
    "length": (1, 1),
    "upper": (1, 1),
    "lower": (1, 1),
    "trim": (1, 1),
    "contains": (2, 2),
    "replace": (3, 3),
    "concat": (1, 50),
    "slice": (2, 3),
    "toText": (1, 1),
    "today": (0, 0),
    "trame": (0, 0),
    "now": (0, 0),
    "date": (1, 1),
    "dateAdd": (3, 3),
    "dateBetween": (3, 3),
    "year": (1, 1),
    "month": (1, 1),
    "day": (1, 1),
    "title": (0, 0),
}

_DAY_MS = 86_400_000
_UNIT_MS = {"minutes": 60_000, "hours": 3_600_000, "days": _DAY_MS, "weeks": 7 * _DAY_MS}
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})Z)?", re.ASCII)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_TO_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", re.ASCII)
# What JavaScript's `trim` removes: Python's `strip` differs on a few characters.
_SPACES = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _is_number(value: Value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _describe(value: Value) -> str:
    if value is None:
        return "empty"
    if isinstance(value, FormulaDate):
        return "date"
    if isinstance(value, bool):
        return "boolean"
    return "number" if _is_number(value) else "text"


def _num(value: Value) -> float | None:
    if value is None:
        return None
    if not _is_number(value):
        raise FormulaError("type", f"number, not {_describe(value)}")
    return float(value)  # type: ignore[arg-type]


def _bounded(text: str) -> str:
    if len(text) > MAX_TEXT:
        raise FormulaError("length")
    return text


def _text(value: Value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise FormulaError("type", f"text, not {_describe(value)}")
    return value


def _bool(value: Value) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        raise FormulaError("type", f"true/false, not {_describe(value)}")
    return value


def _date(value: Value) -> FormulaDate | None:
    if value is None:
        return None
    if not isinstance(value, FormulaDate):
        raise FormulaError("type", f"date, not {_describe(value)}")
    return value


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise FormulaError("number")
    return 0.0 if value == 0 else value


def _moment(value: FormulaDate) -> datetime:
    match = _DATE.fullmatch(value.date)
    if not match:
        raise FormulaError("date", value.date)
    y, mo, d, h, mi = (int(part or 0) for part in match.groups())
    try:
        return datetime(y, mo, d, h, mi, tzinfo=UTC)
    except ValueError as exc:
        raise FormulaError("date", value.date) from exc


def _epoch(value: FormulaDate) -> int:
    return (_moment(value) - _EPOCH) // timedelta(milliseconds=1)


def _from_moment(moment: datetime, with_time: bool) -> FormulaDate:
    day = f"{moment.year:04d}-{moment.month:02d}-{moment.day:02d}"
    return FormulaDate(f"{day}T{moment.hour:02d}:{moment.minute:02d}Z" if with_time else day)


def _from_epoch(ms: float, with_time: bool) -> FormulaDate:
    try:
        return _from_moment(_EPOCH + timedelta(milliseconds=ms), with_time)
    except OverflowError as exc:
        raise FormulaError("number") from exc


def _has_time(value: FormulaDate) -> bool:
    return "T" in value.date


def _add_months(value: FormulaDate, months: int) -> FormulaDate:
    moment = _moment(value)
    total = moment.year * 12 + moment.month - 1 + months
    year, month = divmod(total, 12)
    if not 1 <= year <= 9999:
        raise FormulaError("number")
    last = calendar.monthrange(year, month + 1)[1]
    out = moment.replace(year=year, month=month + 1, day=min(moment.day, last))
    return _from_moment(out, _has_time(value))


def _months_between(a: FormulaDate, b: FormulaDate) -> int:
    x, y = _moment(a), _moment(b)
    months = (x.year - y.year) * 12 + (x.month - y.month)

    def rest(m: datetime) -> int:
        return m.day * _DAY_MS + m.hour * 3_600_000 + m.minute * 60_000

    if months > 0 and rest(x) < rest(y):
        months -= 1
    elif months < 0 and rest(x) > rest(y):
        months += 1
    return months


def number_text(value: float) -> str:
    """A number as JavaScript's `String(n)` writes it."""
    if value == int(value) and abs(value) < 2**53:
        return str(int(value))
    # The shortest digits that give the number back, then zeros: not its exact value.
    text = repr(float(value)).removesuffix(".0")
    if "e" not in text:
        return text
    if 1e-6 <= abs(value) < 1e21:
        return format(Decimal(text), "f")
    mantissa, exponent = text.split("e")
    sign = "-" if exponent.startswith("-") else "+"
    return f"{mantissa}e{sign}{exponent.lstrip('+-').lstrip('0') or '0'}"


def formula_text(value: Value) -> str:
    if value is None:
        return ""
    if isinstance(value, FormulaDate):
        return value.date
    if isinstance(value, bool):
        return "true" if value else "false"
    if _is_number(value):
        return number_text(float(value))
    return str(value)


def _same(a: Value, b: Value) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, FormulaDate) and isinstance(b, FormulaDate):
        return _epoch(a) == _epoch(b)
    return _describe(a) == _describe(b) and a == b


def _compare(op: str, a: Value, b: Value) -> bool:
    if op in ("==", "!="):
        return _same(a, b) if op == "==" else not _same(a, b)
    if a is None or b is None:
        return False
    x: float | str
    y: float | str
    if isinstance(a, FormulaDate) and isinstance(b, FormulaDate):
        x, y = _epoch(a), _epoch(b)
    elif _is_number(a) and _is_number(b):
        x, y = float(a), float(b)  # type: ignore[arg-type]
    elif isinstance(a, str) and isinstance(b, str):
        x, y = a, b
    else:
        raise FormulaError("type", f"{_describe(a)} and {_describe(b)} cannot be compared")
    if op == "<":
        return x < y  # type: ignore[operator]
    if op == "<=":
        return x <= y  # type: ignore[operator]
    if op == ">":
        return x > y  # type: ignore[operator]
    return x >= y  # type: ignore[operator]


def _arithmetic(op: str, a: Value, b: Value) -> Value:
    if op == "+" and (isinstance(a, str) or isinstance(b, str)):
        if isinstance(a, FormulaDate) or isinstance(b, FormulaDate):
            raise FormulaError("type", "date in +")
        return _bounded(formula_text(a) + formula_text(b))
    x, y = _num(a), _num(b)
    if x is None or y is None:
        return None
    if op == "+":
        return _finite(x + y)
    if op == "-":
        return _finite(x - y)
    if op == "*":
        return _finite(x * y)
    if op in ("/", "%"):
        if y == 0:
            raise FormulaError("division")
        return _finite(x / y if op == "/" else math.fmod(x, y))
    try:
        return _finite(math.pow(x, y))
    except (OverflowError, ValueError) as exc:
        raise FormulaError("number") from exc


def _unit(value: Value) -> str:
    name = _text(value)
    if name not in _UNIT_MS and name not in ("months", "years"):
        raise FormulaError("unit", name)
    return name


@dataclass(slots=True)
class Context:
    prop: Callable[[str], Value]
    title: str
    today: str
    now: str
    # Characters gone through so far (`MAX_WORK`).
    work: int = 0

    def spend(self, values: Iterable[Value] = ()) -> None:
        """Counts one step of a formula, and the characters it reads."""
        self.work += STEP + sum(len(value) for value in values if isinstance(value, str))
        if self.work > MAX_WORK:
            raise FormulaError("length")


def evaluate(node: Node, ctx: Context) -> Value:
    ctx.spend()
    match node:
        case Lit(value=value):
            return value
        case Prop(name=name):
            found = ctx.prop(name)
            ctx.spend((found,))
            return found
        case Not(a=a):
            return not _bool(evaluate(a, ctx))
        case Neg(a=a):
            x = _num(evaluate(a, ctx))
            return None if x is None else _finite(-x)
        case Bin(op="and", a=a, b=b):
            return _bool(evaluate(a, ctx)) and _bool(evaluate(b, ctx))
        case Bin(op="or", a=a, b=b):
            return _bool(evaluate(a, ctx)) or _bool(evaluate(b, ctx))
        case Bin(op=op, a=a, b=b):
            left, right = evaluate(a, ctx), evaluate(b, ctx)
            ctx.spend((left, right))
            if op in _COMPARE:
                return _compare(op, left, right)
            return _arithmetic(op, left, right)
        case Call():
            return _call(node, ctx)
    raise FormulaError("syntax")


def _call(node: Call, ctx: Context) -> Value:
    arity = _ARITY.get(node.name)
    if arity is None:
        raise FormulaError("function", node.name)
    if not arity[0] <= len(node.args) <= arity[1]:
        raise FormulaError("arguments", node.name)
    if node.name == "if":
        condition, then, other = node.args
        return evaluate(then, ctx) if _bool(evaluate(condition, ctx)) else evaluate(other, ctx)
    args = [evaluate(arg, ctx) for arg in node.args]
    ctx.spend(args)
    return _FUNCTIONS[node.name](args, ctx)


# Each function gets the evaluated arguments, as many as given, and the context (#566).
type _Function = Callable[[list[Value], Context], Value]


def _arg(args: list[Value], index: int) -> Value:
    """An optional argument: None when absent."""
    return args[index] if index < len(args) else None


def _number_function(apply: Callable[[float], float], domain: bool = True) -> _Function:
    def call(args: list[Value], ctx: Context) -> Value:
        x = _num(args[0])
        if x is None:
            return None
        if not domain and x < 0:
            raise FormulaError("number")
        return _finite(float(apply(x)))

    return call


def _round(args: list[Value], ctx: Context) -> Value:
    x = _num(args[0])
    if x is None:
        return None
    digits = math.trunc(_num(_arg(args, 1)) or 0)
    try:
        scale = 10.0**digits
        return _finite(math.floor(x * scale + 0.5) / scale)
    except (OverflowError, ValueError, ZeroDivisionError) as exc:
        raise FormulaError("number") from exc


def _extreme(pick: Callable[[list[float]], float]) -> _Function:
    def call(args: list[Value], ctx: Context) -> Value:
        numbers = [x for x in (_num(arg) for arg in args) if x is not None]
        return pick(numbers) if numbers else None

    return call


def _to_number(args: list[Value], ctx: Context) -> Value:
    a = args[0]
    if a is None or _is_number(a):
        return a
    if isinstance(a, bool):
        return 1 if a else 0
    raw = _text(a).strip(_SPACES).replace(",", ".", 1)
    if not _TO_NUMBER.fullmatch(raw):
        return None
    number = float(raw)
    return number if math.isfinite(number) else None


def _replace(args: list[Value], ctx: Context) -> Value:
    search = _text(args[1])
    if search == "":
        return _text(args[0])
    source, replacement = _text(args[0]), _text(args[2])
    found = source.count(search)
    if len(source) + found * (len(replacement) - len(search)) > MAX_TEXT:
        raise FormulaError("length")
    return replacement.join(source.split(search))


def _slice(args: list[Value], ctx: Context) -> Value:
    chars = _text(args[0])
    start = _num(args[1])
    end = float(len(chars)) if _arg(args, 2) is None else _num(args[2])
    if start is None or end is None:
        return None
    return chars[math.trunc(start) : math.trunc(end)]


def _to_date(args: list[Value], ctx: Context) -> Value:
    a = args[0]
    if a is None or isinstance(a, FormulaDate):
        return a
    value = FormulaDate(_text(a).strip(_SPACES))
    _moment(value)
    return value


def _date_add(args: list[Value], ctx: Context) -> Value:
    d, n, unit = _date(args[0]), _num(args[1]), _unit(args[2])
    if d is None or n is None:
        return None
    count = math.trunc(n)
    if unit in ("months", "years"):
        return _add_months(d, count * 12 if unit == "years" else count)
    with_time = _has_time(d) or unit in ("minutes", "hours")
    return _from_epoch(_finite(_epoch(d) + count * _UNIT_MS[unit]), with_time)


def _date_between(args: list[Value], ctx: Context) -> Value:
    x_date, y_date, unit = _date(args[0]), _date(args[1]), _unit(args[2])
    if x_date is None or y_date is None:
        return None
    if unit == "months":
        return _months_between(x_date, y_date)
    if unit == "years":
        return math.trunc(_months_between(x_date, y_date) / 12)
    return math.trunc((_epoch(x_date) - _epoch(y_date)) / _UNIT_MS[unit])


def _date_part(part: Callable[[datetime], int]) -> _Function:
    def call(args: list[Value], ctx: Context) -> Value:
        d = _date(args[0])
        return None if d is None else part(_moment(d))

    return call


_FUNCTIONS: dict[str, _Function] = {
    # Values
    "empty": lambda args, ctx: args[0] is None or args[0] == "",
    "toNumber": _to_number,
    "toText": lambda args, ctx: formula_text(args[0]),
    # Numbers
    "abs": _number_function(abs),
    "floor": _number_function(math.floor),
    "ceil": _number_function(math.ceil),
    "sqrt": _number_function(math.sqrt, domain=False),
    "round": _round,
    "min": _extreme(min),
    "max": _extreme(max),
    # Texts
    "length": lambda args, ctx: len(_text(args[0])),
    "upper": lambda args, ctx: _text(args[0]).upper(),
    "lower": lambda args, ctx: _text(args[0]).lower(),
    "trim": lambda args, ctx: _text(args[0]).strip(_SPACES),
    "contains": lambda args, ctx: _text(args[1]) in _text(args[0]),
    "replace": _replace,
    "concat": lambda args, ctx: _bounded("".join(formula_text(a) for a in args)),
    "slice": _slice,
    # The page
    "title": lambda args, ctx: ctx.title,
    "trame": lambda args, ctx: _THREAD,
    # Dates
    "today": lambda args, ctx: FormulaDate(ctx.today),
    "now": lambda args, ctx: FormulaDate(ctx.now),
    "date": _to_date,
    "dateAdd": _date_add,
    "dateBetween": _date_between,
    "year": _date_part(lambda moment: moment.year),
    "month": _date_part(lambda moment: moment.month),
    "day": _date_part(lambda moment: moment.day),
}


@dataclass(frozen=True, slots=True)
class Result:
    value: Value = None
    error: FormulaError | None = None


def run_formula(source: str | Node, ctx: Context) -> Result:
    try:
        node = parse_formula(source) if isinstance(source, str) else source
        return Result(evaluate(node, ctx))
    except FormulaError as error:
        return Result(error=error)
    except RecursionError:
        return Result(error=FormulaError("syntax", "too deep"))
    except ArithmeticError, ValueError, OSError:
        # A number too large for what it is used for, such as a date.
        return Result(error=FormulaError("number"))
