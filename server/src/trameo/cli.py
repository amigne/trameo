"""Point d'entrée `trameo` : `serve`, `worker`, `migrate`, `openapi`, `setup-code`,
`reset-password`, `backup`."""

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
    logger.info("base à jour")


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
        password = getpass("Nouveau mot de passe : ")
        if getpass("Confirmez : ") != password:
            sys.exit("les deux saisies diffèrent")

    async def run() -> None:
        async with lifespan_engine(str(get_settings().database_url)) as engine:
            identity = IdentityService(engine)
            if action == "setup":
                code = await identity.issue_setup_code()
                if code is None:
                    sys.exit("l'instance a déjà des comptes : connectez-vous avec l'un d'eux")
                print(f"Code de configuration : {code}")
                return
            try:
                user = await identity.reset_password(email or "", password)
            except WeakPassword as exc:
                sys.exit(f"mot de passe refusé : {exc}")
            if user is None:
                sys.exit(f"aucun compte avec l'adresse {email}")
            print(f"Mot de passe changé pour {user.email} ; ses sessions sont fermées.")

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
                print(f"État : {health.status} — {health.message}")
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
                        f"La sauvegarde {info.name} ({info.created_at}, preuve : {info.status}) "
                        "va REMPLACER toute la base de l'instance et compléter ses fichiers "
                        "joints.\nArrêtez d'abord l'API et le worker, puis relancez avec --yes."
                    )
                    sys.exit(2)
                if info.status != "ok":
                    logger.warning("la preuve de cette sauvegarde n'a pas réussi : %s", info.error)
                try:
                    result = await service.restore(info.name)
                except BackupError as exc:
                    sys.exit(f"restauration impossible : {exc}")
                print(
                    f"Base restaurée depuis {info.name} ; {result['files_restored']} fichiers "
                    f"joints recopiés sur {result['files']}. Redémarrez l'API (elle migrera la "
                    "base si besoin)."
                )

    asyncio.run(run())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="trameo")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="lancer l'API et la synchro")
    serve.add_argument("--reload", action="store_true", help="rechargement à chaud (dev)")
    serve.add_argument("--migrate", action="store_true", help="migrer la base avant de démarrer")
    sub.add_parser("worker", help="lancer le worker de tâches de fond")
    sub.add_parser("migrate", help="migrer la base jusqu'à la dernière version")
    sub.add_parser("openapi", help="écrire la spécification OpenAPI sur la sortie standard")
    sub.add_parser("setup-code", help="émettre un code pour créer le premier compte")
    reset = sub.add_parser("reset-password", help="changer le mot de passe d'un compte")
    reset.add_argument("email")
    backup = sub.add_parser("backup", help="sauvegardes : run, list, verify, restore")
    backup_sub = backup.add_subparsers(dest="action", required=True)
    backup_sub.add_parser("run", help="faire une sauvegarde maintenant, et la prouver")
    backup_sub.add_parser("list", help="lister les sauvegardes et l'état")
    verify = backup_sub.add_parser("verify", help="prouver de nouveau une sauvegarde")
    verify.add_argument("name")
    restore = backup_sub.add_parser("restore", help="restaurer une sauvegarde (API arrêtée)")
    restore.add_argument("name")
    restore.add_argument("--yes", action="store_true", help="confirmer le remplacement")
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
