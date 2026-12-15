"""Persistence of private student profiles."""


def init(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS profiles "
        "(owner INTEGER PRIMARY KEY, zone TEXT NOT NULL)"
    )


def zone(conn, owner):
    row = conn.execute(
        "SELECT zone FROM profiles WHERE owner=?", (owner,)
    ).fetchone()
    return row["zone"] if row else None


def set_zone(conn, owner, zone_name):
    conn.execute(
        "INSERT INTO profiles(owner, zone) VALUES(?, ?) "
        "ON CONFLICT(owner) DO UPDATE SET zone=excluded.zone",
        (owner, zone_name),
    )


def owners(conn):
    return [row["owner"] for row in conn.execute("SELECT owner FROM profiles")]
