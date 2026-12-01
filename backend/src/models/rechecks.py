from uuid import uuid4

from src.enums import RecheckStatus


SUMMARY = ("id, receipt_id, status, reason, created_at, resolved_at, resolution_note")


def open_for_receipt(conn, receipt_id):
    return conn.execute(
        f"SELECT {SUMMARY} FROM recheck_orders WHERE receipt_id=%s AND status=%s",
        (receipt_id, RecheckStatus.OPEN.value),
    ).fetchone()


def create(conn, receipt_id, reason, actor_id):
    return conn.execute(
        f"""INSERT INTO recheck_orders(id,receipt_id,reason,created_by)
        VALUES (%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING {SUMMARY}""",
        (uuid4(), receipt_id, reason, actor_id),
    ).fetchone()


def retrieve(conn, recheck_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT {SUMMARY} FROM recheck_orders WHERE id=%s {clause}", (recheck_id,),
    ).fetchone()


def resolve(conn, recheck_id, actor_id, note):
    return conn.execute(
        """UPDATE recheck_orders SET status=%s, resolved_at=now(), resolved_by=%s,
        resolution_note=%s WHERE id=%s AND status=%s RETURNING id""",
        (RecheckStatus.RESOLVED.value, actor_id, note, recheck_id, RecheckStatus.OPEN.value),
    ).fetchone()


def list_orders(conn, status, limit, offset):
    where = "WHERE status=%s" if status else ""
    args = (status, limit, offset) if status else (limit, offset)
    return conn.execute(
        f"SELECT {SUMMARY} FROM recheck_orders {where} ORDER BY created_at DESC LIMIT %s OFFSET %s",
        args,
    ).fetchall()
