"""Nothing gives the exact version without a session (#236)."""

import json
from pathlib import Path

import httpx
import pytest

from trameo.api.app import create_app
from trameo.build_info import build_info
from trameo.core.config import Settings


async def test_openapi_is_not_served_in_production() -> None:
    app = create_app(Settings(env="prod"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/api/v1/openapi.json")).status_code == 404
        assert (await client.get("/api/docs")).status_code == 404
    # Still available to the tooling that generates the API client.
    assert "/api/v1/instance" in app.openapi()["paths"]


def test_build_information_from_the_image_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "build.json"
    file.write_text(
        json.dumps(
            {"commit": "0123456789abcdef", "release": "true", "date": "2026-12-09T10:00:00Z"}
        )
    )
    monkeypatch.setenv("TRAMEO_BUILD_FILE", str(file))
    build_info.cache_clear()
    try:
        info = build_info()
    finally:
        build_info.cache_clear()
    assert info.commit == "0123456789ab"
    assert info.release is True
    assert info.date == "2026-12-09T10:00:00Z"
