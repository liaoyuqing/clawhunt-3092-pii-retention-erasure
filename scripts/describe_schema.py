"""Print tables, columns and the alembic revision of the configured schema."""
from __future__ import annotations

import _bootstrap  # noqa: F401  (adds the repository root to sys.path)

from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine


def main() -> int:
    settings = get_settings()
    schema = settings.search_path or "public"
    engine = get_engine()
    with engine.connect() as conn:
        revision = conn.execute(text("select version_num from alembic_version")).scalar_one()
        print(f"schema={schema} alembic_version={revision}")
        tables = conn.execute(
            text(
                "select table_name from information_schema.tables "
                "where table_schema = :schema and table_type = 'BASE TABLE' order by table_name"
            ),
            {"schema": schema},
        ).scalars().all()
        for table in tables:
            columns = conn.execute(
                text(
                    "select column_name, data_type, is_nullable from information_schema.columns "
                    "where table_schema = :schema and table_name = :table order by ordinal_position"
                ),
                {"schema": schema, "table": table},
            ).all()
            print(f"table {table} ({len(columns)} columns)")
            for name, data_type, nullable in columns:
                print(f"  {name} {data_type} nullable={nullable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
