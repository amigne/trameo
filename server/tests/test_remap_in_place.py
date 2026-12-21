"""Ids replaced inside a document, keys and names included (#568)."""

from typing import Any
from uuid import uuid4

from pycrdt import Doc, Map, Text, XmlElement, XmlFragment, XmlText

from trameo.transfer.workspace_archive import remap_in_place


def test_ids_in_names_are_replaced_not_left_behind() -> None:
    old, new = str(uuid4()), str(uuid4())
    doc: Doc[Any] = Doc()
    fragment = doc.get("content", type=XmlFragment)
    element = fragment.children.append(XmlElement("mention", {f"prop-{old}": old, "kind": "page"}))
    inline = fragment.children.append(XmlText())
    inline.insert(0, "lien", {f"comment-{old}": {"id": old}})
    text = doc.get("title", type=Text)
    text.insert(0, "titre", {f"comment-{old}": True})
    values = doc.get("values", type=Map)
    values[old] = "x"

    assert remap_in_place(fragment, {old: new})
    assert remap_in_place(text, {old: new})
    assert remap_in_place(values, {old: new})
    assert dict(element.attributes) == {f"prop-{new}": new, "kind": "page"}
    assert list(inline.diff()) == [("lien", {f"comment-{new}": {"id": new}})]
    assert list(text.diff()) == [("titre", {f"comment-{new}": True})]
    assert dict(values) == {new: "x"}
    # Nothing left to replace: nothing changes.
    assert not remap_in_place(fragment, {old: new})
