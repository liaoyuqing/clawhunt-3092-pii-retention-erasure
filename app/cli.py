"""Operator entry points: run the daily purge once, for cron or a manual replay."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    purge = sub.add_parser("purge-daily", help="run the retention purge once")
    purge.add_argument("--now", default=None, help="ISO-8601 reference time, UTC when no offset is given")
    purge.add_argument("--mock-objects", default="", help="comma separated keys to preload into the mock storage")
    args = parser.parse_args(argv)

    if args.command == "purge-daily":
        if args.mock_objects:
            from app.pii.storage import MockObjectStorage, set_storage

            set_storage(MockObjectStorage([key for key in args.mock_objects.split(",") if key]))
        moment = None
        if args.now:
            moment = datetime.fromisoformat(args.now)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
        from app.tasks import run_daily_purge

        report = run_daily_purge(now=moment)
        print(json.dumps({"task": "site-pii-daily-purge", "report": report}, ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
