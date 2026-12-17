"""Types of the rollup columns (#417, ADR 0055), shared by the documents
(`trameo.documents.rollup`, which re-exports them) and the import (`trameo.transfer`,
which checks a Notion rollup before keeping it, #418). Pure functions, mirror of
`packages/workspace/src/rollup.ts` and `valueType` in `properties.ts`."""

from dataclasses import dataclass
from typing import Literal

ROLLUP_FUNCTIONS = (
    "count",
    "countFilled",
    "countEmpty",
    "countUnique",
    "percentChecked",
    "percentUnchecked",
    "sum",
    "average",
    "min",
    "max",
    "range",
    "list",
)
type RollupType = Literal["number", "date", "text"]
# Errors of a rollup column: relation, column, type, cycle or an unknown function.
type RollupErrorCode = Literal["relation", "column", "type", "cycle", "function"]


@dataclass(frozen=True, slots=True)
class RollupError:
    code: RollupErrorCode


def value_type(kind: str) -> str:
    """Type a value is compared as: a date for the times, a person for the authors, a
    relation for a reverse relation (`valueType` in TS)."""
    if kind in ("createdTime", "editedTime"):
        return "date"
    if kind in ("createdBy", "editedBy"):
        return "person"
    if kind == "reverseRelation":
        return "relation"
    return kind


def rollup_type(fn: str, value_type: str) -> RollupType | RollupError:
    """Type of the result of `fn` over a column compared as `value_type`
    (`column_value_type`), or the error when the function does not apply to it."""
    if fn in ("count", "countFilled", "countEmpty", "countUnique"):
        return "number"
    if fn in ("percentChecked", "percentUnchecked"):
        return "number" if value_type == "checkbox" else RollupError("type")
    if fn in ("sum", "average"):
        return "number" if value_type == "number" else RollupError("type")
    if fn in ("min", "max"):
        if value_type == "number":
            return "number"
        return "date" if value_type == "date" else RollupError("type")
    if fn == "range":
        return "date" if value_type == "date" else RollupError("type")
    if fn == "list":
        return RollupError("type") if value_type == "checkbox" else "text"
    return RollupError("function")
