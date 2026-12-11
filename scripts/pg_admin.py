"""Scratch-schema helper for the evidence run: recreate, list tables, drop."""
from __future__ import annotations

import sys

import _bootstrap  # noqa: F401  (adds the repository root to sys.path)

from sqlalchemy import create_engine, text

from app.config import get_settings


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("recreate", "drop", "tables"):
        print("usage: python scripts/pg_admin.py recreate|drop|tables <schema>")
        return 2
    action, schema = argv[0], argv[1]
    engine = create_engine(get_settings().database_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            if action in ("recreate", "drop"):
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
                if action == "recreate":
                    conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                print(f"schema {schema} {action}d")
            else:
                tables = conn.execute(
                    text(
                        "select table_name from information_schema.tables "
                        "where table_schema = :schema and table_type = 'BASE TABLE' order by table_name"
                    ),
                    {"schema": schema},
                ).scalars().all()
                print(f"schema {schema} tables: " + (", ".join(tables) if tables else "(none)"))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
