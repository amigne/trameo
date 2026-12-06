"""`trameo` entry point: `serve`, `worker`, `migrate`, `openapi`, `setup-code`,
`reset-password`, `backup`, `generate-ai-key`, `rotate-ai-key`."""

import argparse
import asyncio
import json
import logging
import sys

from trameo.core.config import get_settings
from trameo.core.logging import configure_logging

logger = logging.getLogger("trameo")


def _migrate() -> None:
    from trameo.db.migrate import upgrade_head
    from trameo.jobs.app import ensure_schema

    settings = get_settings()
    upgrade_head(str(settings.database_url))
    asyncio.run(ensure_schema())
    logger.info("database up to date")


def _serve(*, reload: bool, migrate: bool) -> None:
    import uvicorn

    if migrate:
        _migrate()
    settings = get_settings()
    uvicorn.run(
        "trameo.api.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        reload=reload,
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_forwarders,
        log_config=None,
    )


def _worker() -> None:
    from trameo.jobs.app import app

    async def run() -> None:
        async with app.open_async():
            await app.run_worker_async(install_signal_handlers=True)

    asyncio.run(run())


def _openapi() -> None:
    from trameo.api.app import create_app

    json.dump(create_app().openapi(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def _with_identity(action: str, email: str | None = None) -> None:
    from getpass import getpass

    from trameo.db.engine import lifespan_engine
    from trameo.identity import IdentityService, WeakPassword

    password = ""
    if action == "reset":
        password = getpass("New password: ")
        if getpass("Confirmez : ") != password:
            sys.exit("the two entries differ")

    async def run() -> None:
        async with lifespan_engine(str(get_settings().database_url)) as engine:
            identity = IdentityService(engine)
            if action == "setup":
                code = await identity.issue_setup_code()
                if code is None:
                    sys.exit("the instance already has accounts: sign in with one of them")
                print(f"Setup code: {code}")
                return
            try:
                user = await identity.reset_password(email or "", password)
            except WeakPassword as exc:
                sys.exit(f"password refused: {exc}")
            if user is None:
                sys.exit(f"no account with the address {email}")
            print(f"Password changed for {user.email}; their sessions are closed.")

    asyncio.run(run())


def _backup(action: str, name: str | None, *, yes: bool) -> None:
    from trameo.backup import BackupBusy, BackupError, BackupInfo, BackupService, settings_from_env

    service = BackupService(settings_from_env())

    def show(info: BackupInfo) -> None:
        size = f"{info.size / 1e6:.1f} Mo"
        detail = f" — {info.error}" if info.error else ""
        print(f"{info.name}  {info.status:<10}  {info.kind:<9}  {size:>10}{detail}")

    async def run() -> None:
        match action:
            case "run":
                try:
                    info = await service.run("manual")
                except BackupBusy as exc:
                    sys.exit(str(exc))
                show(info)
                for check in info.checks:
                    print(f"  {'✓' if check['ok'] else '✗'} {check['name']} : {check['detail']}")
                if info.status != "ok":
                    sys.exit(1)
            case "list":
                health = service.health()
                print(f"Status: {health.status} — {health.message}")
                for info in service.backups():
                    show(info)
            case "verify":
                info = await service.verify(name or "")
                show(info)
                for check in info.checks:
                    print(f"  {'✓' if check['ok'] else '✗'} {check['name']} : {check['detail']}")
                if info.status != "ok":
                    sys.exit(1)
            case "restore":
                info = service.layout.info(name or "")
                if not yes:
                    print(
                        f"Backup {info.name} ({info.created_at}, proof: {info.status}) "
                        "will REPLACE the whole database of the instance and complete its "
                        "attached files.\nStop the API and the worker first, then run again with "
                        "--yes."
                    )
                    sys.exit(2)
                if info.status != "ok":
                    logger.warning("the proof of this backup did not pass: %s", info.error)
                try:
                    result = await service.restore(info.name)
                except BackupError as exc:
                    sys.exit(f"restauration impossible : {exc}")
                print(
                    f"Database restored from {info.name}; {result['files_restored']} attached "
                    f"files copied back out of {result['files']}. Restart the API (it will "
                    "migrate the database if needed)."
                )

    asyncio.run(run())


def _generate_ai_key() -> None:
    from trameo.ai import generate_master_key

    print(generate_master_key())


def _rotate_ai_key() -> None:
    """Encrypts every AI key again with `TRAMEO_AI_KEY`; the old master key is read from
    `TRAMEO_AI_KEY_PREVIOUS` (ADR 0032)."""
    from trameo.ai import AiService, AiUnavailable, MasterKeyError
    from trameo.api.bootstrap import ai_box
    from trameo.db.engine import lifespan_engine

    settings = get_settings()
    try:
        box = ai_box(settings)
    except MasterKeyError as exc:
        sys.exit(str(exc))

    async def run() -> None:
        async with lifespan_engine(str(settings.database_url)) as engine:
            try:
                done, failed = await AiService(engine, box).rotate()
            except AiUnavailable:
                sys.exit("TRAMEO_AI_KEY is not set")
        print(f"{done} AI key(s) encrypted again with the current master key.")
        if failed:
            print(
                f"{failed} key(s) could not be read: set the master key that made them in "
                "TRAMEO_AI_KEY_PREVIOUS and run again, or enter them again."
            )

    asyncio.run(run())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="trameo")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="start the API and sync")
    serve.add_argument("--reload", action="store_true", help="hot reload (dev)")
    serve.add_argument(
        "--migrate", action="store_true", help="migrate the database before starting"
    )
    sub.add_parser("worker", help="start the background job worker")
    sub.add_parser("migrate", help="migrate the database to the latest version")
    sub.add_parser("openapi", help="write the OpenAPI specification to standard output")
    sub.add_parser("setup-code", help="issue a code to create the first account")
    reset = sub.add_parser("reset-password", help="change the password of an account")
    reset.add_argument("email")
    backup = sub.add_parser("backup", help="sauvegardes : run, list, verify, restore")
    backup_sub = backup.add_subparsers(dest="action", required=True)
    backup_sub.add_parser("run", help="make a backup now, and prove it")
    backup_sub.add_parser("list", help="list the backups and the status")
    verify = backup_sub.add_parser("verify", help="prove a backup again")
    verify.add_argument("name")
    restore = backup_sub.add_parser("restore", help="restore a backup (API stopped)")
    restore.add_argument("name")
    restore.add_argument("--yes", action="store_true", help="confirm the replacement")
    sub.add_parser("generate-ai-key", help="print a new master key for TRAMEO_AI_KEY")
    sub.add_parser("rotate-ai-key", help="encrypt the AI keys again with the current TRAMEO_AI_KEY")
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level)
    match args.command:
        case "serve":
            _serve(reload=args.reload, migrate=args.migrate)
        case "worker":
            _worker()
        case "migrate":
            _migrate()
        case "openapi":
            _openapi()
        case "setup-code":
            _with_identity("setup")
        case "reset-password":
            _with_identity("reset", args.email)
        case "backup":
            _backup(args.action, getattr(args, "name", None), yes=getattr(args, "yes", False))
        case "generate-ai-key":
            _generate_ai_key()
        case "rotate-ai-key":
            _rotate_ai_key()
