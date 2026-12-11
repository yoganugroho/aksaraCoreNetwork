"""
Seed the public demo sandbox (docs/design/demo-mode.md §5.4).

    python -m app.cli.seed_demo           # add what is missing; safe on every deploy
    python -m app.cli.seed_demo --reset   # wipe the database and bucket, then seed

Does nothing (and exits 0) unless FEATURE_DEMO_MODE=true, so the migrate step
of every install can run it. --reset is refused without demo mode.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.core.config import settings
from app.demo.seed import run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the public demo sandbox.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="wipe every table and the storage bucket first (demo mode only)",
    )
    args = parser.parse_args(argv)

    if not settings.feature_demo_mode:
        if args.reset:
            print("Refused: --reset needs FEATURE_DEMO_MODE=true.", file=sys.stderr)
            return 1
        print("FEATURE_DEMO_MODE is off: nothing to seed.")
        return 0

    created = asyncio.run(run(reset=args.reset))
    print("Demo seeded." if created else "Demo already seeded; nothing to add.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
