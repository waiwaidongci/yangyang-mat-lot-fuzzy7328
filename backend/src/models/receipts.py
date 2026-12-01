from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = ("id, run_id, coupon_id, instrument_id, wet_reading, original_grade, "
           "status, reason, basis, created_at, updated_at")


def upsert(conn, run_id, coupon_id, instrument_id, wet_reading, original_grade,
           status, reason, basis, actor_id):
    return conn.execute(
        f"""INSERT INTO acceptance_receipts
        (id,run_id,coupon_id,instrument_id,wet_reading,original_grade,status,reason,basis,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (run_id,coupon_id) DO UPDATE SET
            instrument_id=EXCLUDED.instrument_id,
            wet_reading=EXCLUDED.wet_reading,
            original_grade=EXCLUDED.original_grade,
            status=EXCLUDED.status,
            reason=EXCLUDED.reason,
            basis=EXCLUDED.basis,
            created_by=EXCLUDED.created_by,
            updated_at=now()
        RETURNING {SUMMARY}""",
        (uuid4(), run_id, coupon_id, instrument_id, wet_reading, original_grade,
         status, reason, Jsonb(basis), actor_id),
    ).fetchone()


def retrieve_for_coupon(conn, run_id, coupon_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT {SUMMARY} FROM acceptance_receipts WHERE run_id=%s AND coupon_id=%s {clause}",
        (run_id, coupon_id),
    ).fetchone()


def by_id(conn, receipt_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT {SUMMARY} FROM acceptance_receipts WHERE id=%s {clause}", (receipt_id,),
    ).fetchone()


def accepted_for_run(conn, run_id):
    """某运行下全部已签收单据，作废比对后用于重评。"""
    return conn.execute(
        f"SELECT {SUMMARY} FROM acceptance_receipts WHERE run_id=%s AND status='accepted' "
        "ORDER BY created_at, coupon_id",
        (run_id,),
    ).fetchall()


def list_for_run(conn, run_id, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM acceptance_receipts WHERE run_id=%s "
        "ORDER BY created_at DESC, coupon_id LIMIT %s OFFSET %s",
        (run_id, limit, offset),
    ).fetchall()
