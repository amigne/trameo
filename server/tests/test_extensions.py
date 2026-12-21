"""Extension modules installed from the interface (#108): packages, loading, API."""

import base64
import io
import json
import stat
import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from sqlalchemy import insert, select

from tests.conftest import Account, MakeAccount
from trameo.automations.models import Automation
from trameo.blocks.registry import BlockRegistry, installed_modules
from trameo.plugins import loader, pack
from trameo.plugins.loader import ACTIVATION, activate, read_state
from trameo.plugins.package import PackageError, read_package, trusted_keys
from trameo.plugins.shared_imports import SharedImportError, rewrite

CLIENT = """import{jsx as e}from"react/jsx-runtime";import*as R from"react";
import D,{defineModule as d}from"@trameo/module-api";import"./style.js";
export default d({id:"demo",name:"Demo",api:"^1.0",blocks:[]});"""


# A fixed date: `writestr(name, …)` stamps the current time, so the same content built
# two seconds apart would not give the same checksum (#372).
FIXED_DATE = (2026, 1, 1, 0, 0, 0)


def _entry(name: str) -> zipfile.ZipInfo:
    return zipfile.ZipInfo(name, date_time=FIXED_DATE)


def wheel(name: str = "trameo_demo", *, tag: str = "py3-none-any", body: str = "") -> bytes:
    """A small wheel whose module declares block and automation entry points."""
    buffer = io.BytesIO()
    dist = f"{name}-1.0.0.dist-info"
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            _entry(f"{name}/__init__.py"),
            body
            or (
                "from trameo_module_api import BlockConverter, BlockModule\n"
                "module = BlockModule(id='demo', name='Demo', api='^1.0', blocks=(\n"
                "    BlockConverter('demoBlock', lambda node, ctx: 'demo!'),))\n"
            ),
        )
        archive.writestr(
            _entry(f"{dist}/METADATA"), f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n"
        )
        archive.writestr(_entry(f"{dist}/WHEEL"), f"Wheel-Version: 1.0\nTag: {tag}\n")
        archive.writestr(
            _entry(f"{dist}/entry_points.txt"), f"[trameo.blocks]\ndemo = {name}:module\n"
        )
        archive.writestr(_entry(f"{dist}/RECORD"), "")
    return buffer.getvalue()


def manifest(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "demo",
        "name": "Demo",
        "version": "1.0.0",
        "author": "Tests",
        "source": "https://example.org/demo",
        "license": "BSD-3-Clause",
        "api": "^1.0",
        "client": "dist/index.js",
        "server": {
            "wheels": ["python/trameo_demo-1.0.0-py3-none-any.whl"],
            "blocks": "trameo_demo:module",
        },
        "contributes": {"blocks": ["demoBlock"]},
        "permissions": ["network"],
    }
    data.update(changes)
    return data


def build(
    folder: Path,
    *,
    data: dict[str, Any] | None = None,
    files: dict[str, bytes] | None = None,
    name: str = "demo.zip",
) -> Path:
    path = folder / name
    entries: dict[str, bytes] = {
        "trameo-module.json": json.dumps(data or manifest()).encode(),
        "dist/index.js": CLIENT.encode(),
        "dist/style.js": b"export const x = 1;",
        "dist/demo.css": b".demo { color: red; }",
        "python/trameo_demo-1.0.0-py3-none-any.whl": wheel(),
    }
    entries.update(files or {})
    with zipfile.ZipFile(path, "w") as archive:
        for entry, body in entries.items():
            archive.writestr(_entry(entry), body)
    return path


# --- Shared imports ----------------------------------------------------------------------


def test_shared_imports_are_read_from_the_application() -> None:
    out = rewrite(CLIENT)
    assert 'const{jsx:e}=globalThis.__trameoShared["react/jsx-runtime"];' in out
    assert 'const R=globalThis.__trameoShared["react"];' in out
    assert 'const D=(globalThis.__trameoShared["@trameo/module-api"]).default' in out
    assert 'const{defineModule:d}=globalThis.__trameoShared["@trameo/module-api"];' in out
    assert 'import"./style.js"' in out
    assert "from" not in out.split("export default")[0]


@pytest.mark.parametrize(
    "code",
    [
        'import x from "lodash";',
        'export * from "react";',
        'const r = import("react");',
        'import "left-pad";',
    ],
)
def test_other_bare_imports_are_refused(code: str) -> None:
    with pytest.raises(SharedImportError):
        rewrite(code)


# --- Packages ----------------------------------------------------------------------------


def test_a_package_is_read(tmp_path: Path) -> None:
    package = read_package(build(tmp_path), limit_mb=5, keys={})
    assert package.manifest.id == "demo"
    assert package.signature.status == "none"
    assert len(package.sha256) == 64
    assert package.warnings == ()


@pytest.mark.parametrize(
    ("files", "data", "message"),
    [
        ({"../evil.py": b"x"}, None, "unsafe path"),
        ({}, manifest(api="^2.0"), "module API"),
        ({}, manifest(client="dist/missing.js"), "is missing"),
        (
            {"python/trameo_demo-1.0.0-cp27-cp27m-win32.whl": wheel(tag="cp27-cp27m-win32")},
            manifest(
                server={
                    "wheels": ["python/trameo_demo-1.0.0-cp27-cp27m-win32.whl"],
                    "blocks": "trameo_demo:module",
                }
            ),
            "not built for this Python",
        ),
        (
            {},
            manifest(
                server={
                    "wheels": ["python/trameo_demo-1.0.0-py3-none-any.whl"],
                    "blocks": "trameo_demo:other",
                }
            ),
            "entry points",
        ),
        ({"dist/index.js": b'import x from "lodash";'}, None, "neither shared nor bundled"),
        ({"trameo-module.json": b"{"}, None, "not valid JSON"),
        (
            {"python/trameo_demo-1.0.0-py3-none-any.whl": wheel(name="trameo")},
            manifest(
                server={
                    "wheels": ["python/trameo_demo-1.0.0-py3-none-any.whl"],
                    "blocks": "trameo:module",
                }
            ),
            "a package of Trameo itself",
        ),
    ],
)
def test_bad_packages_are_refused(
    tmp_path: Path, files: dict[str, bytes], data: dict[str, Any] | None, message: str
) -> None:
    path = build(tmp_path, data=data, files=files)
    with pytest.raises(PackageError, match=message):
        read_package(path, limit_mb=5, keys={})


WHEEL = "python/trameo_demo-1.0.0-py3-none-any.whl"


def _with(extra: Callable[[zipfile.ZipFile], None]) -> bytes:
    """The demo wheel with more entries."""
    buffer = io.BytesIO(wheel())
    with zipfile.ZipFile(buffer, "a") as archive:
        extra(archive)
    return buffer.getvalue()


def _link(archive: zipfile.ZipFile) -> None:
    info = zipfile.ZipInfo("trameo_demo/secrets")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    archive.writestr(info, "/etc/passwd")


def _many(archive: zipfile.ZipFile) -> None:
    for index in range(5001):
        archive.writestr(f"trameo_demo/f{index}.txt", b"")


def _big(archive: zipfile.ZipFile) -> None:
    archive.writestr("trameo_demo/big.bin", b"0" * (21 * 1024 * 1024), zipfile.ZIP_DEFLATED)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (_link, "links are not allowed"),
        (lambda a: a.writestr("trameo_demo/../../evil.py", b"x"), "unsafe path"),
        (_many, "too many files"),
        (_big, "expands too much"),
    ],
)
def test_wheels_are_checked_as_the_package(
    tmp_path: Path, extra: Callable[[zipfile.ZipFile], None], message: str
) -> None:
    """#363: the files of the wheels pass the package's own checks."""
    path = build(tmp_path, files={WHEEL: _with(extra)})
    with pytest.raises(PackageError, match=message):
        read_package(path, limit_mb=5, keys={})


def test_imports_of_the_core_are_reported(tmp_path: Path) -> None:
    body = "from trameo.core.config import get_settings\nmodule = None\n"
    path = build(tmp_path, files={"python/trameo_demo-1.0.0-py3-none-any.whl": wheel(body=body)})
    package = read_package(path, limit_mb=5, keys={})
    assert any("trameo.core.config" in w for w in package.warnings)


def test_signatures(tmp_path: Path) -> None:
    private, public = pack.keygen()
    path = build(tmp_path)
    assert pack.sign(path, private.encode()) == public
    assert read_package(path, limit_mb=5, keys={}).signature.status == "unknown"
    trusted = read_package(path, limit_mb=5, keys=trusted_keys(public))
    assert trusted.signature.status == "trusted"
    assert trusted.signature.key == public
    # A file changed after signing breaks the signature.
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("dist/extra.js", b"export const y = 2;")
    with pytest.raises(PackageError, match="signature does not match"):
        read_package(path, limit_mb=5, keys=trusted_keys(public))


def test_pack_builds_the_reference_module_folder(tmp_path: Path) -> None:
    folder = tmp_path / "module"
    (folder / "dist").mkdir(parents=True)
    (folder / "python").mkdir()
    (folder / "trameo-module.json").write_text(json.dumps(manifest()))
    (folder / "dist" / "index.js").write_text(CLIENT)
    (folder / "dist" / "style.js").write_text("export const x = 1;")
    (folder / "python" / "trameo_demo-1.0.0-py3-none-any.whl").write_bytes(wheel())
    path = pack.pack(folder, tmp_path / "out.zip")
    assert sorted(zipfile.ZipFile(path).namelist()) == [
        "dist/index.js",
        "dist/style.js",
        "python/trameo_demo-1.0.0-py3-none-any.whl",
        "trameo-module.json",
    ]
    assert read_package(path, limit_mb=5, keys={}).manifest.id == "demo"


def test_trusted_keys_must_be_keys() -> None:
    key = Ed25519PrivateKey.generate().public_key()
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    text = base64.b64encode(raw).decode()
    assert list(trusted_keys(f"{text}, ")) == [text]
    with pytest.raises(ValueError, match="not a key"):
        trusted_keys("nope")


# --- Loading at start --------------------------------------------------------------------


@pytest.fixture
def fresh_activation() -> Iterator[None]:
    path = list(sys.path)
    ACTIVATION.reset()
    yield
    ACTIVATION.reset()
    sys.path[:] = path
    for name in [n for n in sys.modules if n == "trameo_demo" or n.startswith("trameo_demo.")]:
        del sys.modules[name]


def install_on_disk(folder: Path, package: Path) -> str:
    sha = read_package(package, limit_mb=5, keys={}).sha256
    (folder / "packages").mkdir(parents=True, exist_ok=True)
    package.replace(folder / "packages" / "demo.zip")
    loader.write_state(folder, [loader.Installed("demo", "1.0.0", sha, "demo.zip")])
    return sha


@pytest.mark.usefixtures("fresh_activation")
def test_an_installed_module_is_loaded_at_start(tmp_path: Path) -> None:
    modules = tmp_path / "modules"
    install_on_disk(modules, build(tmp_path))
    result = activate(modules, safe_mode=False)
    assert result.loaded == ("demo",)
    registry = BlockRegistry(installed_modules())
    assert "demoBlock" in registry.blocks
    assert registry.to_markdown({"type": "doc", "content": [{"type": "demoBlock"}]}) == "demo!\n"


@pytest.mark.usefixtures("fresh_activation")
def test_a_changed_package_is_not_loaded(tmp_path: Path) -> None:
    modules = tmp_path / "modules"
    install_on_disk(modules, build(tmp_path))
    with zipfile.ZipFile(modules / "packages" / "demo.zip", "a") as archive:
        archive.writestr("dist/extra.js", b"alert(1)")
    result = activate(modules, safe_mode=False)
    assert result.loaded == ()
    assert result.errors == {"demo": "checksum"}
    assert "demoBlock" not in BlockRegistry(installed_modules()).blocks


@pytest.mark.usefixtures("fresh_activation")
def test_a_wheel_with_a_link_is_not_unpacked(tmp_path: Path) -> None:
    """#363: the checks hold at start too, not only at install."""
    modules = tmp_path / "modules"
    install_on_disk(modules, build(tmp_path))
    package = modules / "packages" / "demo.zip"
    build(tmp_path, files={WHEEL: _with(_link)}, name="linked.zip").replace(package)
    loader.write_state(
        modules, [loader.Installed("demo", "1.0.0", loader.sha256_file(package), "demo.zip")]
    )
    result = activate(modules, safe_mode=False)
    assert result.errors == {"demo": "unreadable"}
    assert result.loaded == ()


@pytest.mark.usefixtures("fresh_activation")
def test_safe_mode_loads_no_module(tmp_path: Path) -> None:
    modules = tmp_path / "modules"
    install_on_disk(modules, build(tmp_path))
    result = activate(modules, safe_mode=True)
    assert result.safe_mode
    assert result.loaded == ()


# --- API ---------------------------------------------------------------------------------


@pytest.fixture
def modules_dir(app: FastAPI, tmp_path: Path) -> Iterator[Path]:
    extensions = app.state.services.extensions
    before = extensions.modules_dir
    extensions.modules_dir = tmp_path / "modules"
    ACTIVATION.reset()
    yield extensions.modules_dir
    extensions.modules_dir = before
    ACTIVATION.reset()


async def inspect(client: httpx.AsyncClient, admin: Account, path: Path) -> httpx.Response:
    return await client.post(
        "/api/v1/admin/modules/inspect",
        content=path.read_bytes(),  # noqa: ASYNC240 (a small test file)
        headers={**admin.headers, "Content-Type": "application/zip"},
    )


async def test_only_administrators_install(
    client: httpx.AsyncClient, make_account: MakeAccount, modules_dir: Path, tmp_path: Path
) -> None:
    owner = await make_account()
    for method, url in [
        ("GET", "/api/v1/admin/modules"),
        ("POST", "/api/v1/admin/modules/inspect"),
        ("POST", "/api/v1/admin/modules/install"),
        ("GET", "/api/v1/admin/modules/events"),
    ]:
        response = await client.request(method, url, headers=owner.headers, json={})
        assert response.status_code == 403, url
    del modules_dir, tmp_path


async def test_install_update_configure_remove(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    modules_dir: Path,
    tmp_path: Path,
) -> None:
    checked = await inspect(client, admin, build(tmp_path))
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert body["manifest"]["id"] == "demo"
    assert body["manifest"]["permissions"] == ["network"]
    assert body["signature"] == "none"
    assert body["installed_version"] is None
    sha = body["sha256"]

    wrong = await client.post(
        "/api/v1/admin/modules/install",
        json={"sha256": sha, "confirm": "dem"},
        headers=admin.headers,
    )
    assert wrong.status_code == 400
    assert wrong.json()["code"] == "confirm"

    installed = await client.post(
        "/api/v1/admin/modules/install",
        json={"sha256": sha, "confirm": "demo"},
        headers=admin.headers,
    )
    assert installed.status_code == 200, installed.text
    # Installed, not running in this process until it starts again.
    assert installed.json()["status"] == "restart"
    state = read_state(modules_dir)
    assert [(m.id, m.sha256) for m in state] == [("demo", sha)]
    assert (modules_dir / "packages" / state[0].file).is_file()
    assert (await client.get("/api/v1/modules")).json() == {"safe_mode": False, "modules": []}

    # As if the server had started again: the devices get the client side.
    ACTIVATION.loaded = ("demo",)
    ACTIVATION.errors = {}
    listed = (await client.get("/api/v1/modules")).json()["modules"]
    assert [m["id"] for m in listed] == ["demo"]
    assert listed[0]["styles"] == [listed[0]["url"].replace("index.js", "demo.css")]
    sheet = await client.get(listed[0]["styles"][0])
    assert sheet.headers["content-type"].startswith("text/css")
    script = await client.get(listed[0]["url"])
    assert script.status_code == 200
    assert script.headers["content-type"].startswith("text/javascript")
    assert "immutable" in script.headers["cache-control"]
    assert "globalThis.__trameoShared" in script.text
    missing = await client.get(listed[0]["url"].replace("index.js", "../../etc/passwd"))
    assert missing.status_code == 404
    stale = await client.get(listed[0]["url"].replace(sha[:16], "0" * 16))
    assert stale.status_code == 404

    # The same package again is refused; an update adds a permission.
    again = await inspect(client, admin, build(tmp_path))
    assert again.status_code == 409
    newer = build(tmp_path, data=manifest(version="1.1.0", permissions=["network", "secrets"]))
    update = (await inspect(client, admin, newer)).json()
    assert update["installed_version"] == "1.0.0"
    assert update["added_permissions"] == ["secrets"]

    # An automation that uses the module is suspended when it is disabled.
    engine = app.state.engine
    async with engine.begin() as conn:
        automation_id = (
            await conn.execute(
                insert(Automation)
                .values(
                    workspace_id=UUID(admin.workspace_id),
                    name="Uses demo",
                    trigger={"type": "manual", "config": {}},
                    steps=[{"id": "a", "type": "action", "action": "x.demo.go", "config": {}}],
                    author_id=UUID(admin.user_id),
                )
                .returning(Automation.id)
            )
        ).scalar_one()
    scoped = await client.patch(
        "/api/v1/admin/modules/demo",
        json={"workspace_ids": [admin.workspace_id]},
        headers=admin.headers,
    )
    assert scoped.json()["workspace_ids"] == [admin.workspace_id]
    # Elsewhere, its automation steps are refused.
    other = await make_account()
    elsewhere = await client.post(
        f"/api/v1/workspaces/{other.workspace_id}/automations",
        json={
            "name": "Elsewhere",
            "trigger": {"type": "manual", "config": {}},
            "steps": [{"id": "a", "type": "action", "action": "x.demo.go", "config": {}}],
        },
        headers=other.headers,
    )
    assert elsewhere.status_code == 422
    assert "not available in this workspace" in elsewhere.json()["detail"]

    # Listed only to the members of its workspaces, with only theirs (#362).
    def listed_ids(response: httpx.Response) -> dict[str, list[str]]:
        return {m["id"]: m["workspace_ids"] for m in response.json()["modules"]}

    assert "demo" not in listed_ids(await client.get("/api/v1/modules"))
    assert "demo" not in listed_ids(await client.get("/api/v1/modules", headers=other.headers))
    mine = listed_ids(await client.get("/api/v1/modules", headers=admin.headers))
    assert mine["demo"] == [admin.workspace_id]
    disabled = await client.patch(
        "/api/v1/admin/modules/demo", json={"enabled": False}, headers=admin.headers
    )
    assert disabled.json()["status"] == "disabled"
    assert read_state(modules_dir) == []
    async with engine.connect() as conn:
        row = (await conn.execute(select(Automation).where(Automation.id == automation_id))).one()
    assert (row.state, row.suspended_reason) == ("suspended", "module")

    refused = await client.request(
        "DELETE", "/api/v1/admin/modules/demo", json={"confirm": "x"}, headers=admin.headers
    )
    assert refused.status_code == 400
    removed = await client.request(
        "DELETE", "/api/v1/admin/modules/demo", json={"confirm": "demo"}, headers=admin.headers
    )
    assert removed.status_code == 204
    assert not list((modules_dir / "packages").glob("*.zip"))
    assert (await client.get("/api/v1/admin/modules", headers=admin.headers)).json()[
        "modules"
    ] == []

    events = (await client.get("/api/v1/admin/modules/events", headers=admin.headers)).json()
    actions = [e["action"] for e in events if e["module_id"] == "demo"][:4]
    assert actions == ["remove", "disable", "scope", "install"]
    assert events[-1]["sha256"] == sha or any(e["sha256"] == sha for e in events)
    async with engine.begin() as conn:
        await conn.execute(Automation.__table__.delete().where(Automation.id == automation_id))


async def test_a_module_cannot_take_a_built_in_block(
    client: httpx.AsyncClient, admin: Account, modules_dir: Path, tmp_path: Path
) -> None:
    taken = build(tmp_path, data=manifest(contributes={"blocks": ["paragraph"]}))
    response = await inspect(client, admin, taken)
    assert response.status_code == 409
    assert "paragraph" in response.json()["detail"]
    core = build(tmp_path, data=manifest(id="core"), name="core.zip")
    assert (await inspect(client, admin, core)).status_code in (400, 409)
    del modules_dir


async def test_inspect_a_package_by_its_address(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    modules_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#562: HTTPS only, the size limit, and answers other than 200."""
    package = build(tmp_path).read_bytes()
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        match request.url.path:
            case "/demo.zip":
                return httpx.Response(200, content=package)
            case "/big.zip":
                return httpx.Response(200, content=b"x" * (2 * 1024 * 1024))
            case "/down.zip":
                raise httpx.ConnectError("unreachable", request=request)
            case _:
                return httpx.Response(404)

    extensions = app.state.services.extensions
    monkeypatch.setattr(extensions, "_transport", httpx.MockTransport(answer))
    monkeypatch.setattr(extensions, "max_mb", 1)

    async def inspect_url(url: str, account: Account = admin) -> httpx.Response:
        return await client.post(
            "/api/v1/admin/modules/inspect-url", json={"url": url}, headers=account.headers
        )

    owner = await make_account()
    assert (await inspect_url("https://modules.example/demo.zip", owner)).status_code == 403
    for refused in (
        "http://modules.example/demo.zip",
        "https://user:secret@modules.example/demo.zip",
        "ftp://modules.example/demo.zip",
        "not an address",
    ):
        response = await inspect_url(refused)
        assert (response.status_code, response.json()["code"]) == (400, "bad_url"), refused
    assert asked == []

    missing = await inspect_url("https://modules.example/missing.zip")
    assert (missing.status_code, missing.json()["code"]) == (400, "download_failed")
    down = await inspect_url("https://modules.example/down.zip")
    assert (down.status_code, down.json()["code"]) == (400, "download_failed")
    big = await inspect_url("https://modules.example/big.zip")
    assert (big.status_code, big.json()["code"]) == (413, "too_large")

    checked = await inspect_url("https://modules.example/demo.zip")
    assert checked.status_code == 200, checked.text
    assert checked.json()["manifest"]["id"] == "demo"
    # Nothing left behind but the package kept for its installation.
    pending = list((modules_dir / "pending").glob(".upload-*"))
    assert pending == []
