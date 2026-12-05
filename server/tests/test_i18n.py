"""Server-made text in the person's language, and error codes (ADR 0027)."""

import ast
import re
import string
from pathlib import Path

import httpx
import pytest

from trameo.core.i18n import best_language, language_of, speaking, tr
from trameo.core.locales import CATALOGS

SOURCE = Path(__file__).resolve().parents[1] / "src" / "trameo"


def _keys() -> set[str]:
    keys: set[str] = set()
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "tr"
            ):
                first = node.args[0] if node.args else None
                message = f"{path}: tr() takes a literal text, for the catalog check"
                assert isinstance(first, ast.Constant), message
                assert isinstance(first.value, str), message
                keys.add(first.value)
    return keys


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


@pytest.mark.parametrize("language", sorted(CATALOGS))
def test_catalog_covers_the_code(language: str) -> None:
    catalog = CATALOGS[language]
    keys = _keys()
    assert sorted(keys - catalog.keys()) == [], "texts without a translation"
    assert sorted(catalog.keys() - keys) == [], "translations no code uses"
    for key, value in catalog.items():
        assert value, key
        assert _fields(value) == _fields(key), key


def test_languages() -> None:
    assert language_of("fr-CH") == "fr"
    assert language_of("de-DE") is None
    assert best_language("de-CH, fr;q=0.8, en;q=0.5") == "fr"
    assert best_language("fr;q=0, en") == "en"
    assert best_language(None) is None
    with speaking("fr"):
        assert tr("{source} import", source="Notion") == "Import Notion"
    assert tr("{source} import", source="Notion") == "Notion import"
    assert re.match(r"^Untitled$", tr("Untitled"))


@pytest.mark.db
async def test_errors_carry_a_code(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"email": "personne@example.org", "password": "x" * 12}
    )
    assert response.status_code == 401
    assert response.json() == {
        "detail": "Incorrect address or password",
        "code": "bad_credentials",
        "params": {},
    }
    response = await client.get("/api/v1/workspaces")
    assert response.json()["code"] == "login_required"
