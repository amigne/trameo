"""Typing formulas (#455): each formula typed once, the same types as before."""

import random
import time
from collections.abc import Callable

from trameo.documents import formula
from trameo.documents.properties import PropertyDef, formula_types

BASES = [
    PropertyDef("n", "N", "number", "filled", "n"),
    PropertyDef("t", "T", "text", "filled", "t"),
    PropertyDef("d", "D", "date", "filled", "d"),
]


def _formula(index: int, source: str) -> PropertyDef:
    return PropertyDef(
        f"f{index}", f"F{index}", "formula", "filled", f"f{index:03d}", formula=source
    )


def _uncached(props: list[PropertyDef]) -> dict[str, formula.FormulaType]:
    """The typing before #455, kept as the reference: no cache at all."""
    by_name = {p.name.lower(): p for p in props}
    typing: set[str] = set()

    def type_of(prop: PropertyDef) -> formula.FormulaType:
        try:
            tree = formula.parse_formula(prop.formula)
        except formula.FormulaError:
            return "any"
        if prop.id in typing:
            return "any"
        typing.add(prop.id)
        try:
            return formula.formula_type(tree, read)
        finally:
            typing.discard(prop.id)

    def read(name: str) -> formula.FormulaType:
        target = by_name.get(name.lower())
        if target is None:
            return "any"
        if target.type == "formula":
            return type_of(target)
        return {"number": "number", "date": "date"}.get(target.type, "text")

    return {p.id: type_of(p) for p in props if p.type == "formula"}


def _random_formulas(rng: random.Random, count: int) -> list[PropertyDef]:
    names = [p.name for p in BASES] + [f"F{i}" for i in range(count)]

    def term() -> str:
        return f'prop("{rng.choice(names)}")'

    forms: list[Callable[[], str]] = [
        term,
        lambda: f"{term()} + {term()}",
        lambda: f"if(true, {term()}, {term()})",
        lambda: f"{term()} + 1",
        lambda: '"x" + ' + term(),
    ]
    return [_formula(i, rng.choice(forms)()) for i in range(count)]


def test_types_are_those_of_the_uncached_typing() -> None:
    # Random formulas reading each other, cycles included, in any order.
    rng = random.Random(455)  # noqa: S311 - reproducible test data, not a secret
    for _ in range(300):
        props = [*BASES, *_random_formulas(rng, rng.randint(1, 8))]
        rng.shuffle(props)
        assert formula_types(props) == _uncached(props), [p.formula for p in props]


def test_formulas_reading_the_previous_ones_are_typed_at_once() -> None:
    # 200 formulas, each reading the 20 previous ones (exponential before #455).
    props = [*BASES, _formula(0, 'prop("N")')]
    for k in range(1, 200):
        props.append(_formula(k, " + ".join(f'prop("F{i}")' for i in range(max(0, k - 20), k))))
    start = time.perf_counter()
    types = formula_types(props)
    # Parsing included; without the cache, this would not end (each formula doubles it).
    # A wide margin (#561): the bound catches the blow-up, not a slow CI machine.
    assert time.perf_counter() - start < 2
    assert types["f199"] == "number"
