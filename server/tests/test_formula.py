"""Formulas (#94): the server gives the same results as the client on the shared cases."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from trameo.documents.formula import FormulaDate, number_text
from trameo.documents.properties import OptionDef, PropertyDef, formula_results, normalize_value

CASES = json.loads(
    (Path(__file__).parents[2] / "packages/workspace/src/formula-cases.json").read_text("utf-8")
)
NOW = datetime(2026, 12, 11, 10, 30, tzinfo=UTC)


def _prop(index: int, raw: dict[str, Any]) -> PropertyDef:
    return PropertyDef(
        f"p{index:02d}",
        raw["name"],
        raw["type"],
        "filled",
        f"p{index:02d}",
        tuple(
            OptionDef(o["id"], o["name"], "gray", str(i))
            for i, o in enumerate(raw.get("options", []))
        ),
        formula=raw.get("formula", ""),
    )


def _run(source: str) -> Any:
    props = [_prop(i, raw) for i, raw in enumerate(CASES["properties"])]
    props.append(PropertyDef("zz", "Case", "formula", "filled", "zz", formula=source))
    values = {
        p.id: normalize_value(p, raw.get("value"))
        for p, raw in zip(props, CASES["properties"], strict=False)
        if p.type != "formula"
    }
    return formula_results(props, values, CASES["title"], CASES["people"], NOW)["zz"]


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["formula"])
def test_shared_cases(case: dict[str, Any]) -> None:
    assert CASES["today"] == NOW.strftime("%Y-%m-%d")
    result = _run(case["formula"])
    if "error" in case:
        assert result.error is not None
        assert result.error.code == case["error"]
        return
    assert result.error is None, result.error
    expected = case["value"]
    if isinstance(expected, dict):
        assert result.value == FormulaDate(expected["date"])
    else:
        assert result.value == expected
        assert type(result.value) is not bool or type(expected) is bool


@pytest.mark.parametrize(
    ("number", "text"),
    [
        (3.0, "3"),
        (0.1, "0.1"),
        (1e21, "1e+21"),
        (1.5e-7, "1.5e-7"),
        (1e-5, "0.00001"),
        (-2.5, "-2.5"),
    ],
)
def test_numbers_are_written_like_javascript(number: float, text: str) -> None:
    assert number_text(number) == text


def test_exports_read_the_computed_value() -> None:
    """`page_values` (exports, rows API) gives the formula's value, the title included."""
    import uuid

    from pycrdt import Doc, Map, Text

    from trameo.documents.properties import page_values

    doc: Doc = Doc()
    props = doc.get("properties", type=Map)
    cost, half = str(uuid.uuid4()), str(uuid.uuid4())
    props[cost] = Map({"name": "Cost", "type": "number", "order": "a0"})
    props[half] = Map(
        {
            "name": "Label",
            "type": "formula",
            "order": "a1",
            "formula": 'title() + ": " + prop("Cost") / 2',
        }
    )
    page = uuid.uuid4()
    doc.get("pages", type=Map)[str(page)] = Map({"title": Text("Tram"), f"prop:{cost}": 3})
    values = {prop.name: value for prop, value in page_values(doc, page)}
    assert values == {"Cost": 3, "Label": "Tram: 1.5"}
