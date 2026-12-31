"""`trameo` entry point: `serve`, `worker`, `migrate`, `openapi`, `setup-code`,
`reset-password`, `backup`, `generate-secrets-key`, `rotate-secrets-key`."""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from trameo.core.config import get_settings
from trameo.core.logging import configure_logging

logger = logging.getLogger("trameo")


def _migrate() -> None:
    from trameo.db.migrate import UnknownRevision, upgrade_head
    from trameo.jobs.app import ensure_schema

    settings = get_settings()
    try:
        upgrade_head(str(settings.database_url))
    except UnknownRevision as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc
    asyncio.run(ensure_schema())
    logger.info("database up to date")


def _serve(*, reload: bool, migrate: bool) -> None:
    import uvicorn

    if migrate:
        _migrate()
    settings = get_settings()
    forwarders = settings.trusted_forwarders
    logger.info("Forwarded headers believed from: %s", forwarders)
    if settings.env == "prod":
        from trameo.core.network import wide_networks

        if wide := wide_networks(forwarders):
            logger.warning(
                "TRAMEO_FORWARDED_ALLOW_IPS trusts wide ranges (%s): any client there can "
                "choose its address. Give only the address or network of the proxy in front "
                "of the API.",
                ", ".join(wide),
            )
    uvicorn.run(
        "trameo.api.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        reload=reload,
        proxy_headers=True,
        forwarded_allow_ips=forwarders,
        log_config=None,
    )


def _worker() -> None:
    from trameo.backup import settings_from_env
    from trameo.backup.crypto import CryptoError
    from trameo.jobs.app import app
    from trameo.plugins.loader import activate, watch_state

    # Backup keys that do not fit stop the worker at once, not at the night's backup.
    try:
        settings_from_env(check=True)
    except CryptoError as exc:
        sys.exit(str(exc))
    # Extension modules (#108): the same as the server's; a change restarts the worker.
    settings = get_settings()
    activate(
        settings.modules_dir,
        safe_mode=settings.modules_safe_mode,
        limit_mb=settings.modules_max_mb,
    )
    watch_state(settings.modules_dir)

    async def run() -> None:
        async with app.open_async():
            await app.run_worker_async(install_signal_handlers=True)

    asyncio.run(run())


def _openapi(public: bool) -> None:
    from trameo.api.app import create_app
    from trameo.api.public import public_openapi

    document = create_app().openapi()
    if public:
        document = public_openapi(document)
    json.dump(document, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def _with_identity(action: str, email: str | None = None) -> None:
    from getpass import getpass

    from trameo.db.engine import lifespan_engine
    from trameo.identity import IdentityService, WeakPassword

    password = ""
    if action == "reset":
        password = getpass("New password: ")
        if getpass("Confirm: ") != password:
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
            print(
                f"Password changed for {user.email}; their sessions are closed and their"
                " access tokens revoked."
            )

    asyncio.run(run())


def _backup(
    action: str,
    name: str | None,
    *,
    yes: bool,
    allow_clear: bool,
    allow_unsigned: bool,
    skip_faulty_files: bool,
) -> None:
    from trameo.backup import BackupBusy, BackupError, BackupInfo, BackupService, settings_from_env
    from trameo.backup.age import new_identity
    from trameo.backup.crypto import CryptoError
    from trameo.backup.signature import new_signing_key

    if action == "keys":
        # A post-quantum age identity and its recipient (#590): the recipient for the
        # server, the identity kept away from it, or given to it to read the backups back.
        try:
            identity, recipient = new_identity(get_settings().age_keygen)
        except CryptoError as exc:
            sys.exit(str(exc))
        print(f"TRAMEO_BACKUP_RECIPIENTS={recipient}")
        print(f"TRAMEO_BACKUP_IDENTITY={identity}")
        # Another key, for the server (ADR 0062): it tells the backups of this instance.
        print(f"TRAMEO_BACKUP_SIGNING_KEY={new_signing_key()}")
        return
    try:
        service = BackupService(settings_from_env())
    except CryptoError as exc:
        sys.exit(str(exc))

    def show(info: BackupInfo) -> None:
        size = f"{info.size / 1e6:.1f} MB"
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
                try:
                    service.require(name or "")
                    info = await service.verify(
                        name or "", allow_clear=allow_clear, allow_unsigned=allow_unsigned
                    )
                except BackupError as exc:
                    sys.exit(f"proof refused: {exc}")
                show(info)
                for check in info.checks:
                    print(f"  {'✓' if check['ok'] else '✗'} {check['name']} : {check['detail']}")
                if info.status != "ok":
                    sys.exit(1)
            case "restore":
                try:
                    service.require(name or "")
                except BackupError as exc:
                    sys.exit(f"restore refused: {exc}")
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
                    result = await service.restore(
                        info.name,
                        allow_clear=allow_clear,
                        allow_unsigned=allow_unsigned,
                        skip_faulty_files=skip_faulty_files,
                    )
                except BackupError as exc:
                    sys.exit(f"restore failed: {exc}")
                print(
                    f"Database restored from {info.name}; {result['files_restored']} attached "
                    f"files copied back out of {result['files']}. Restart the API (it will "
                    "migrate the database if needed)."
                )
                if result["files_skipped"]:
                    print(
                        f"{result['files_skipped']} attached files are missing: the backup does "
                        "not have them, or holds them damaged. See the warnings above."
                    )

    asyncio.run(run())


def _generate_secrets_key() -> None:
    from trameo.core.crypto import generate_master_key

    print(generate_master_key())


def _rotate_secrets_key() -> None:
    """Encrypts every stored secret again with `TRAMEO_SECRETS_KEY`; the old master key is
    read from `TRAMEO_SECRETS_KEY_PREVIOUS` (ADR 0032)."""
    from trameo.ai import MasterKeyError
    from trameo.api.bootstrap import secrets_box
    from trameo.api.secrets_rotation import rotate_secrets
    from trameo.db.engine import lifespan_engine

    settings = get_settings()
    try:
        box = secrets_box(settings)
    except MasterKeyError as exc:
        sys.exit(str(exc))
    if box is None:
        sys.exit("TRAMEO_SECRETS_KEY is not set")

    async def run() -> None:
        async with lifespan_engine(str(settings.database_url)) as engine:
            report = await rotate_secrets(engine, box)
        for store, (done, failed) in report.items():
            print(f"{store}: {done} encrypted again, {failed} unreadable.")
        if any(failed for _, failed in report.values()):
            print(
                "Some secrets could not be read: set the master key that made them in "
                "TRAMEO_SECRETS_KEY_PREVIOUS and run again, or enter them again."
            )
        else:
            print("Every stored secret now uses the current master key.")
        if settings.master_key_previous:
            print(
                "Web Push notifications are signed with a key derived from the master key: "
                "the browsers and phones subscribed must turn push notifications on again."
            )

    asyncio.run(run())


def _rewrite_page_links(*, yes: bool) -> None:
    """Turns the web links to pages of this instance into page links (#806)."""
    from trameo.api.bootstrap import build_services
    from trameo.api.link_rewrite import instance_origin, other_sessions, rewrite_page_links
    from trameo.db.engine import lifespan_engine
    from trameo.plugins.loader import activate

    settings = get_settings()
    origin = instance_origin(settings.public_url)
    if origin is None:
        print(
            "TRAMEO_PUBLIC_URL is not set: only the links written /p/<id> are recognized, not "
            "those that start with the address of the instance."
        )

    async def run() -> None:
        async with lifespan_engine(str(settings.database_url)) as engine:
            if yes and await other_sessions(engine):
                sys.exit(
                    "The database is in use: stop the API and the worker first, then run again."
                )
            # The search index reads the blocks of the modules, as in the API.
            activate(
                settings.modules_dir,
                safe_mode=settings.modules_safe_mode,
                limit_mb=settings.modules_max_mb,
            )
            services = build_services(engine, settings)
            links = pages = 0
            workspace = None
            async for report in rewrite_page_links(services, [origin] if origin else [], apply=yes):
                if report.workspace != workspace:
                    workspace = report.workspace
                    print(f"\n{workspace}")
                found = report.found
                page = f"{report.title or 'Untitled'} ({report.page_id})"
                links += found.links
                pages += bool(found.links)
                details = [f"{found.links} link(s)"] if found.links else []
                for count, why in (
                    (found.formatted, "left as they are: formatted"),
                    (found.commented, "left as they are: in a commented passage"),
                    (found.unknown, "left as they are: no such page in the workspace"),
                ):
                    if count:
                        details.append(f"{count} {why}")
                if details:
                    print(
                        f"  {report.title or 'Untitled'} ({report.page_id}): {'; '.join(details)}"
                    )
                for address in found.bare:
                    print(f"  {page}: text {address}")
            if yes:
                print(f"\n{links} link(s) rewritten in {pages} page(s). Start the API again.")
            else:
                print(
                    f"\n{links} link(s) to rewrite in {pages} page(s). Nothing was changed: stop "
                    "the API and the worker, make a backup, then run again with --yes."
                )

    asyncio.run(run())


def _module(args: argparse.Namespace) -> None:
    from trameo.plugins import pack

    match args.action:
        case "pack":
            print(pack.pack(args.folder, args.output))
        case "keygen":
            private, public = pack.keygen()
            print(private, end="")
            print(f"# public key, for TRAMEO_MODULES_TRUSTED_KEYS: {public}")
        case "sign":
            print(pack.sign(args.package, args.key.read_bytes()))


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
    openapi = sub.add_parser("openapi", help="write the OpenAPI specification to standard output")
    openapi.add_argument(
        "--public", action="store_true", help="only the public API, promised stable"
    )
    sub.add_parser("setup-code", help="issue a code to create the first account")
    reset = sub.add_parser("reset-password", help="change the password of an account")
    reset.add_argument("email")
    backup = sub.add_parser("backup", help="backups: run, list, verify, restore")
    backup_sub = backup.add_subparsers(dest="action", required=True)
    backup_sub.add_parser("run", help="make a backup now, and prove it")
    backup_sub.add_parser("list", help="list the backups and the status")
    verify = backup_sub.add_parser("verify", help="prove a backup again")
    verify.add_argument("name")
    restore = backup_sub.add_parser("restore", help="restore a backup (API stopped)")
    restore.add_argument("name")
    restore.add_argument("--yes", action="store_true", help="confirm the replacement")
    restore.add_argument(
        "--skip-faulty-files",
        action="store_true",
        help="restore the rest when attached files of the backup are missing or damaged",
    )
    for command in (verify, restore):
        command.add_argument(
            "--allow-clear",
            action="store_true",
            help="accept a backup that is not encrypted, on an instance that encrypts its own",
        )
        command.add_argument(
            "--allow-unsigned",
            action="store_true",
            help="accept a backup that the signing key of this instance did not sign",
        )
    backup_sub.add_parser(
        "keys",
        help="print a new post-quantum age identity, its recipient, and a new signing key",
    )
    sub.add_parser(
        "generate-secrets-key",
        help="print a new master key for TRAMEO_SECRETS_KEY",
    )
    sub.add_parser(
        "rotate-secrets-key",
        help=(
            "encrypt every stored secret again with the current TRAMEO_SECRETS_KEY (AI keys, "
            "MCP servers, automations, notification channels); push subscriptions end"
        ),
    )
    rewrite = sub.add_parser(
        "rewrite-page-links",
        help="turn the web links to pages of this instance into page links (API stopped)",
    )
    rewrite.add_argument(
        "--yes", action="store_true", help="rewrite them; without it, only list them"
    )
    module = sub.add_parser("module", help="build and sign extension module packages")
    module_sub = module.add_subparsers(dest="action", required=True)
    pack = module_sub.add_parser("pack", help="zip a module's folder into a package")
    pack.add_argument("folder", type=Path)
    pack.add_argument("-o", "--output", type=Path)
    module_sub.add_parser("keygen", help="print a new signing key and its public part")
    sign = module_sub.add_parser("sign", help="sign a package with a private key (PEM file)")
    sign.add_argument("package", type=Path)
    sign.add_argument("--key", type=Path, required=True)
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)
    match args.command:
        case "serve":
            _serve(reload=args.reload, migrate=args.migrate)
        case "worker":
            _worker()
        case "migrate":
            _migrate()
        case "openapi":
            _openapi(args.public)
        case "setup-code":
            _with_identity("setup")
        case "reset-password":
            _with_identity("reset", args.email)
        case "backup":
            _backup(
                args.action,
                getattr(args, "name", None),
                yes=getattr(args, "yes", False),
                allow_clear=getattr(args, "allow_clear", False),
                allow_unsigned=getattr(args, "allow_unsigned", False),
                skip_faulty_files=getattr(args, "skip_faulty_files", False),
            )
        case "rewrite-page-links":
            _rewrite_page_links(yes=args.yes)
        case "module":
            _module(args)
        case "generate-secrets-key":
            _generate_secrets_key()
        case "rotate-secrets-key":
            _rotate_secrets_key()
