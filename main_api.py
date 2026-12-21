"""VTAgent service: the HTTP API, and the setup of organisations (tenants).

    python main_api.py serve [--host 127.0.0.1] [--port 8080]
    python main_api.py create-tenant <id> "<name>" <admin email> [--google]
    python main_api.py migrate

Needs VTAGENT_DATABASE_URL (see .env.example). Documents are indexed by main_worker.py, run beside it."""

import argparse
import getpass
from pathlib import Path

from config import settings
from observability import console, log, setup_logging

WEB_DIST = Path(__file__).parent / "web" / "dist"  # the built web UI, served at / when present


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1", help="0.0.0.0 only behind a firewall or in a container")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument("--forwarded-allow-ips", default="127.0.0.1",
                       help="proxies whose X-Forwarded-For names the client (failed sign-ins are counted per client);"
                            " '*' only when nothing but the proxy can reach the API")
    tenant = commands.add_parser("create-tenant", help="create an organisation with its first administrator")
    tenant.add_argument("tenant_id", help="lower-case letters, digits and '-'; also its folder of files")
    tenant.add_argument("name")
    tenant.add_argument("admin_email")
    tenant.add_argument("--google", action="store_true", help="the administrator signs in with Google, no password")
    commands.add_parser("migrate", help="bring the database schema up to date")
    args = parser.parse_args()

    setup_logging()
    log.info("settings: %s", settings.model_dump_json())  # secrets print masked
    if args.command == "serve":
        import uvicorn

        from api.app import create_app
        from service_factory import build_services

        uvicorn.run(create_app(build_services(), WEB_DIST), host=args.host, port=args.port, proxy_headers=True,
                    forwarded_allow_ips=args.forwarded_allow_ips)
    elif args.command == "create-tenant":
        from service_factory import database
        from services.tenancy.service import create_tenant

        password = None if args.google else getpass.getpass(f"password for {args.admin_email}: ")
        db = database()
        db.migrate()
        tenant = create_tenant(db, args.tenant_id, args.name, args.admin_email, password)
        console.print(f"[green]created[/] {tenant.id} ({tenant.name}); administrator {args.admin_email}")
    else:
        from service_factory import database

        console.print(f"applied: {database().migrate() or 'nothing, up to date'}")


if __name__ == "__main__":
    main()
