"""Point d'entrée `trameo` : `serve`, `worker`, `migrate`, `openapi`, `setup-code`,
`reset-password`."""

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
        forwarded_allow_ips="*",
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
