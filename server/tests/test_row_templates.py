"""Row templates of a database (#19) are not rows: the API and the CSV export skip them."""

from typing import Any
from uuid import uuid4

from pycrdt import Doc

from trameo.api.v1.pages import database_csv
from trameo.documents.rows import database_rows
from trameo.documents.tree import NewItem, add_items


def test_row_templates_are_not_rows() -> None:
    root: Doc[Any] = Doc()
    base, row, template = uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Livres"),
            NewItem(row, "page", "Dune", parent_id=base),
            NewItem(template, "page", "Nouveau livre", parent_id=base, template=True),
        ],
        None,
    )
    assert [n.id for n in database_rows(root, base)] == [row]
    assert database_csv(root, Doc(), base).splitlines()[1:] == ["Dune"]
