"""Copy your local SQLite data into the cloud Postgres database.

Usage (PowerShell):
    $env:DB_URL = "postgresql://..."; .venv\\Scripts\\python.exe migrate.py

It replaces the contents of the cloud tables with what is in hostel.db, so the
cloud copy always matches your PC. Safe to run again later to re-sync.
"""
import sqlite3
import sys

import config
import db

TABLES = ["beds", "tenants", "payments"]


def _columns(conn, table: str) -> list[str]:
    return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if not config.DB_URL:
        print("DB_URL is empty. Set it to your Postgres connection string first.")
        return

    source = sqlite3.connect(config.DB_PATH)
    source.row_factory = sqlite3.Row

    db.init_db()
    with db.connection() as target:
        for table in reversed(TABLES):
            target.execute(f"DELETE FROM {table}")

        grand_total = 0
        for table in TABLES:
            cols = _columns(source, table)
            rows = source.execute(
                f"SELECT {','.join(cols)} FROM {table} ORDER BY id"
            ).fetchall()
            if not rows:
                print(f"  {table}: 0 rows")
                continue

            values = [[row[col] for col in cols] for row in rows]
            # One INSERT per row keeps this portable across both backends.
            for row_values in values:
                target.execute(
                    f"INSERT INTO {table} ({','.join(cols)}) "
                    f"VALUES ({','.join('?' * len(cols))})",
                    row_values,
                )
            print(f"  {table}: {len(rows)} rows")
            grand_total += len(rows)

        # Postgres sequences must continue after the imported ids.
        if config.DB_URL:
            for table in TABLES:
                target.execute(
                    "SELECT setval("
                    f"pg_get_serial_sequence('{table}', 'id'), "
                    f"GREATEST((SELECT COALESCE(MAX(id), 0) FROM {table}), 1), true)"
                )

    print(f"✅ Copied {grand_total} rows to the cloud database.")


if __name__ == "__main__":
    main()
