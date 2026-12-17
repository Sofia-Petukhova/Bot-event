"""Upgrade pre-timezone databases in the bootstrap transaction."""


def add_column(conn, table, column, declaration):
    fields = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in fields:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")


def backfill_zones(conn):
    for table in ("tasks", "schedule_entries"):
        conn.execute(
            f"UPDATE {table} SET timezone=("
            f"SELECT zone FROM profiles WHERE owner={table}.owner"
            ") WHERE timezone IS NULL"
        )
    conn.execute(
        "UPDATE schedule_exceptions SET timezone=("
        "SELECT timezone FROM schedule_entries WHERE id=entry_id"
        ") WHERE moved_day IS NOT NULL AND timezone IS NULL"
    )
