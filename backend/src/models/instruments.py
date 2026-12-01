from uuid import uuid4


SUMMARY = "id, code, is_baseline, created_at"


def insert(conn, code, is_baseline, actor_id):
    return conn.execute(
        "INSERT INTO instruments(id,code,is_baseline,created_by) VALUES (%s,%s,%s,%s) "
        f"RETURNING {SUMMARY}",
        (uuid4(), code, is_baseline, actor_id),
    ).fetchone()


def by_code(conn, code, lock=False):
    statement = "SELECT * FROM instruments WHERE code=%s FOR UPDATE" if lock else \
        "SELECT * FROM instruments WHERE code=%s"
    return conn.execute(statement, (code,)).fetchone()


def by_id(conn, instrument_id):
    return conn.execute("SELECT * FROM instruments WHERE id=%s", (instrument_id,)).fetchone()


def baseline(conn):
    return conn.execute("SELECT * FROM instruments WHERE is_baseline").fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM instruments ORDER BY created_at DESC, code LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()
