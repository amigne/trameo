"""The `backup` and `rotate-secrets-key` commands (#562)."""

from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

import trameo.backup as backup_module
from trameo import cli
from trameo.backup import BackupBusy, BackupError, BackupInfo
from trameo.core.config import Settings
from trameo.core.crypto import generate_master_key


def _info(name: str, status: str = "ok", error: str | None = None) -> BackupInfo:
    return BackupInfo(
        name=name,
        kind="manual",
        created_at="2026-12-21T03:30:00Z",
        status=status,  # type: ignore[arg-type]
        size=2_500_000,
        counts={},
        files=3,
        verified_at=None,
        error=error,
        checks=[{"name": "dump", "ok": status == "ok", "detail": "read back"}],
    )


@dataclass
class FakeLayout:
    infos: dict[str, BackupInfo]

    def info(self, name: str) -> BackupInfo:
        return self.infos[name]


@dataclass
class FakeService:
    """What the command calls, without PostgreSQL."""

    outcome: str = "ok"
    restored: list[str] = field(default_factory=list)
    allowed: list[bool] = field(default_factory=list)
    unsigned: list[bool] = field(default_factory=list)
    layout: FakeLayout = field(
        default_factory=lambda: FakeLayout({"b1": _info("b1"), "b2": _info("b2", "failed")})
    )

    async def run(self, kind: str) -> BackupInfo:
        if self.outcome == "busy":
            raise BackupBusy("a backup is already running")
        return _info("b3", self.outcome, None if self.outcome == "ok" else "pg_dump failed")

    def health(self) -> Any:
        return type("Health", (), {"status": "ok", "message": "last backup proven"})()

    def require(self, name: str) -> None:
        if name not in self.layout.infos:
            raise BackupError(f"no backup named {name!r}")

    def backups(self) -> list[BackupInfo]:
        return list(self.layout.infos.values())

    async def verify(
        self, name: str, *, allow_clear: bool = False, allow_unsigned: bool = False
    ) -> BackupInfo:
        return self.layout.infos[name]

    async def restore(
        self,
        name: str,
        *,
        allow_clear: bool = False,
        allow_unsigned: bool = False,
        skip_faulty_files: bool = False,
    ) -> dict[str, int]:
        self.allowed.append(allow_clear)
        self.unsigned.append(allow_unsigned)
        if name == "b2":
            raise BackupError("the dump is unreadable")
        self.restored.append(name)
        return {"files_restored": 2, "files": 3, "files_skipped": 1 if skip_faulty_files else 0}


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> FakeService:
    fake = FakeService()
    monkeypatch.setattr(backup_module, "settings_from_env", lambda: None)
    monkeypatch.setattr(backup_module, "BackupService", lambda settings: fake)
    monkeypatch.setattr(cli, "configure_logging", lambda level: None)
    return fake


def test_backup_keys(
    capsys: pytest.CaptureFixture[str], service: FakeService, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A post-quantum age identity and its recipient (#590); age itself in test_backup_age.
    import trameo.backup.age as age_module

    monkeypatch.setattr(
        age_module, "new_identity", lambda keygen: ("AGE-SECRET-KEY-PQ-1ABC", "age1pq1abc")
    )
    cli.main(["backup", "keys"])
    *out, signing = capsys.readouterr().out.splitlines()
    assert signing.startswith("TRAMEO_BACKUP_SIGNING_KEY=tbk-sign-")
    assert out == [
        "TRAMEO_BACKUP_RECIPIENTS=age1pq1abc",
        "TRAMEO_BACKUP_IDENTITY=AGE-SECRET-KEY-PQ-1ABC",
    ]


def test_backup_run_list_and_verify(
    capsys: pytest.CaptureFixture[str], service: FakeService
) -> None:
    cli.main(["backup", "run"])
    out = capsys.readouterr().out
    assert "b3" in out
    assert "2.5 MB" in out
    assert "✓ dump" in out
    service.outcome = "failed"
    with pytest.raises(SystemExit) as failed:
        cli.main(["backup", "run"])
    assert failed.value.code == 1
    assert "pg_dump failed" in capsys.readouterr().out
    service.outcome = "busy"
    with pytest.raises(SystemExit, match="already running"):
        cli.main(["backup", "run"])

    cli.main(["backup", "list"])
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "Status: ok — last backup proven"
    assert "b1" in out
    assert "b2" in out
    cli.main(["backup", "verify", "b1"])
    assert "✓ dump" in capsys.readouterr().out
    with pytest.raises(SystemExit) as refused:
        cli.main(["backup", "verify", "b2"])
    assert refused.value.code == 1


@pytest.mark.parametrize("action", ["verify", "restore"])
def test_an_unknown_backup_is_named(service: FakeService, action: str) -> None:
    with pytest.raises(SystemExit, match="refused: no backup named 'b9'"):
        cli.main(["backup", action, "b9"])
    assert service.restored == []


def test_backup_restore_asks_for_yes(
    capsys: pytest.CaptureFixture[str], service: FakeService
) -> None:
    with pytest.raises(SystemExit) as asked:
        cli.main(["backup", "restore", "b1"])
    assert asked.value.code == 2
    assert "--yes" in capsys.readouterr().out
    assert service.restored == []
    cli.main(["backup", "restore", "b1", "--yes"])
    assert service.restored == ["b1"]
    cli.main(["backup", "restore", "b1", "--yes", "--allow-clear"])
    cli.main(["backup", "restore", "b1", "--yes", "--allow-unsigned"])
    assert service.allowed == [False, True, False]
    assert service.unsigned == [False, False, True]
    out = capsys.readouterr().out
    assert "2 attached files copied back out of 3" in out
    assert "are missing" not in out
    cli.main(["backup", "restore", "b1", "--yes", "--skip-faulty-files"])
    assert "1 attached files are missing" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="restore failed: the dump is unreadable"):
        cli.main(["backup", "restore", "b2", "--yes"])


def test_rotate_secrets_key(
    app: FastAPI, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Against the test database, with a new master key: what it cannot read is reported
    and left as it is, so the other tests are not disturbed."""
    current: Settings = app.state.services.settings
    key = SecretStr(generate_master_key())
    monkeypatch.setattr(cli, "configure_logging", lambda level: None)
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: current.model_copy(update={"secrets_key": key, "secrets_key_previous": None}),
    )
    cli.main(["rotate-secrets-key"])
    out = capsys.readouterr().out
    for store in ("AI keys and MCP servers", "automation secrets", "notification channel"):
        assert f"{store}" in out
    assert "encrypted again" in out
    assert (
        "Every stored secret now uses the current master key." in out
        or "Some secrets could not be read" in out
    )
    # A previous key: the push subscriptions end, and the command says so.
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: current.model_copy(update={"secrets_key": key, "secrets_key_previous": key}),
    )
    cli.main(["rotate-secrets-key"])
    assert "Web Push notifications" in capsys.readouterr().out

    monkeypatch.setattr(
        cli, "get_settings", lambda: current.model_copy(update={"secrets_key": None})
    )
    with pytest.raises(SystemExit, match="TRAMEO_SECRETS_KEY is not set"):
        cli.main(["rotate-secrets-key"])
