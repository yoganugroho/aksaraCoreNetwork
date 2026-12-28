"""
Install, list and remove the web interface's language packs from the server
(tasks/web-i18n L3), the same as the admin page does.

    python -m app.cli.language_pack install PACK.json
    python -m app.cli.language_pack install-bundled
    python -m app.cli.language_pack list
    python -m app.cli.language_pack remove LOCALE

A refused pack prints every problem and exits 2. install-bundled, which the
migrate step runs on every deploy, adds the packs that come with the app to a new
install and updates older ones; it exits 0 even if one is refused, because a
translation must not stop a deploy.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path


async def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The web interface's language packs.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install", help="install or replace a pack").add_argument(
        "file", type=Path
    )
    sub.add_parser("install-bundled", help="install or update the app's own packs")
    sub.add_parser("list", help="the installed packs")
    sub.add_parser("remove", help="remove a pack").add_argument("locale")
    args = parser.parse_args(argv)

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.core.config import settings
    from app.i18n import service
    from app.i18n.packs import PackError

    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if args.command == "install":
                try:
                    pack = json.loads(args.file.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    print(f"Can't read {args.file}: {exc}", file=sys.stderr)
                    return 2
                try:
                    row, checked = await service.install(db, pack, None)
                except PackError as error:
                    print("The pack can't be installed:", file=sys.stderr)
                    for p in error.problems:
                        print(f"  - {p}", file=sys.stderr)
                    return 2
                print(
                    f"Installed {row.name} ({row.locale}) {row.version}: "
                    f"{row.translated} of {row.total} messages translated"
                    + (
                        f", {len(checked.dropped)} unknown keys dropped"
                        if checked.dropped
                        else ""
                    )
                    + "."
                )
            elif args.command == "install-bundled":
                try:
                    changed = await service.install_bundled(db)
                except PackError as error:
                    print("The app's own pack can't be installed:", file=sys.stderr)
                    for p in error.problems:
                        print(f"  - {p}", file=sys.stderr)
                    return 0
                for row in changed:
                    print(f"Installed {row.name} ({row.locale}) {row.version}.")
                if not changed:
                    print("Language packs: nothing to install or update.")
            elif args.command == "list":
                for row in await service.installed(db):
                    print(
                        f"{row.locale}\t{row.name}\t{row.version}\t{row.translated}/{row.total}"
                    )
            else:
                if args.locale == "en" or not await service.remove(db, args.locale):
                    print(
                        f"No language pack {args.locale!r} to remove.", file=sys.stderr
                    )
                    return 2
                print(f"Removed {args.locale}.")
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(run(argv))


if __name__ == "__main__":
    sys.exit(main())
