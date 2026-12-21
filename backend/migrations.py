"""Explicit, idempotent schema migrations for Twiggy Genie (SQLite and PostgreSQL).

Does not rely on SQLAlchemy create_all() to alter existing tables.
Preserves all existing rows and relationships; safe to execute repeatedly.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine, inspect, text

from backend.config import get_settings
from backend.db import create_db_engine

SUPPORTED_DIALECTS = frozenset({"sqlite", "postgresql"})

# Hardcoded migration targets (table_name, column_name, constraint_name).
# Never constructed from untrusted input.
TAX_COLUMN_TARGETS: tuple[tuple[str, str, str], ...] = (
    ("order_confirmations", "tax", "ck_confirmations_tax"),
    ("orders", "tax", "ck_orders_tax"),
)


@dataclass(frozen=True)
class MigrationResult:
    """Structured report of a migration run."""

    dialect: str
    tables_checked: tuple[str, ...]
    tables_missing: tuple[str, ...]
    columns_added: tuple[str, ...]
    columns_already_present: tuple[str, ...]
    backfilled_rows: int
    status: str  # "migrated" | "up_to_date" | "no_target_tables"


def build_add_tax_column_sql(dialect: str, table_name: str, column_name: str, constraint_name: str) -> str:
    """Return dialect-specific ALTER TABLE DDL for an integer INR non-negative tax column."""
    if dialect == "sqlite":
        return (
            f"ALTER TABLE {table_name} "
            f"ADD COLUMN {column_name} INTEGER NOT NULL DEFAULT 0 "
            f"CHECK ({column_name} >= 0)"
        )
    if dialect == "postgresql":
        return (
            f"ALTER TABLE {table_name} "
            f"ADD COLUMN IF NOT EXISTS {column_name} INTEGER NOT NULL DEFAULT 0 "
            f"CONSTRAINT {constraint_name} CHECK ({column_name} >= 0)"
        )
    raise ValueError(
        f"Unsupported database dialect {dialect!r}; supported dialects are {sorted(SUPPORTED_DIALECTS)}."
    )


def run_migrations(engine: Engine) -> MigrationResult:
    """Apply explicit, transactional schema migrations to an existing database.

    Currently manages:
    - Adding `tax` (INTEGER NOT NULL DEFAULT 0 CHECK (tax >= 0)) to
      `order_confirmations` and `orders`, preserving existing rows with tax = 0.
    """
    dialect = engine.dialect.name
    if dialect not in SUPPORTED_DIALECTS:
        raise ValueError(
            f"Unsupported database dialect {dialect!r}; supported dialects are {sorted(SUPPORTED_DIALECTS)}."
        )

    tables_checked: list[str] = []
    tables_missing: list[str] = []
    columns_added: list[str] = []
    columns_already_present: list[str] = []
    backfilled_rows = 0

    with engine.begin() as conn:
        inspector = inspect(conn)
        existing_tables = set(inspector.get_table_names())

        for table_name, column_name, constraint_name in TAX_COLUMN_TARGETS:
            qualified = f"{table_name}.{column_name}"
            if table_name not in existing_tables:
                tables_missing.append(table_name)
                continue

            tables_checked.append(table_name)
            existing_columns = {col["name"] for col in inspector.get_columns(table_name)}

            if column_name in existing_columns:
                columns_already_present.append(qualified)
                continue

            ddl = build_add_tax_column_sql(dialect, table_name, column_name, constraint_name)
            conn.execute(text(ddl))

            # Defensive backfill: ensure any NULL rows become 0 explicitly.
            result = conn.execute(
                text(f"UPDATE {table_name} SET {column_name} = 0 WHERE {column_name} IS NULL")
            )
            if result.rowcount and result.rowcount > 0:
                backfilled_rows += int(result.rowcount)

            columns_added.append(qualified)

    if columns_added:
        status = "migrated"
    elif not tables_checked:
        status = "no_target_tables"
    else:
        status = "up_to_date"

    return MigrationResult(
        dialect=dialect,
        tables_checked=tuple(tables_checked),
        tables_missing=tuple(tables_missing),
        columns_added=tuple(columns_added),
        columns_already_present=tuple(columns_already_present),
        backfilled_rows=backfilled_rows,
        status=status,
    )


def main() -> None:
    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    try:
        result = run_migrations(engine)
    finally:
        engine.dispose()

    print(
        f"Migration status={result.status} | dialect={result.dialect} | "
        f"checked={list(result.tables_checked)} | "
        f"missing={list(result.tables_missing)} | "
        f"added={list(result.columns_added)} | "
        f"already_present={list(result.columns_already_present)} | "
        f"backfilled_rows={result.backfilled_rows}"
    )


if __name__ == "__main__":
    main()
