from src.enums import ComparisonStatus


SUMMARY = ("c.id, c.seq, c.instrument_a, c.instrument_b, c.reading_a, c.reading_b, "
           "c.tolerance, c.status, c.void_reason, c.created_at, c.voided_at")


def insert(conn, instrument_a, instrument_b, reading_a, reading_b, tolerance, actor_id):
    return conn.execute(
        """INSERT INTO comparisons(instrument_a,instrument_b,reading_a,reading_b,tolerance,created_by)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id, seq, status, created_at""",
        (instrument_a, instrument_b, reading_a, reading_b, tolerance, actor_id),
    ).fetchone()


def retrieve(conn, comparison_id, lock=False):
    clause = "FOR UPDATE" if lock else ""
    return conn.execute(
        f"""SELECT {SUMMARY}, a.code AS code_a, b.code AS code_b,
        ua.username AS created_by_name
        FROM comparisons c
        JOIN instruments a ON a.id=c.instrument_a
        JOIN instruments b ON b.id=c.instrument_b
        JOIN users ua ON ua.id=c.created_by
        WHERE c.id=%s {clause}""",
        (comparison_id,),
    ).fetchone()


def active_edges(conn):
    """有效比对边，附带两台仪器编码，供领域层构图。"""
    return conn.execute(
        """SELECT c.id AS comparison_id, c.instrument_a, c.instrument_b,
        a.code AS code_a, b.code AS code_b, c.reading_a, c.reading_b, c.tolerance
        FROM comparisons c
        JOIN instruments a ON a.id=c.instrument_a
        JOIN instruments b ON b.id=c.instrument_b
        WHERE c.status=%s ORDER BY c.seq""",
        (ComparisonStatus.ACTIVE.value,),
    ).fetchall()


def mark_void(conn, comparison_id, actor_id, reason):
    return conn.execute(
        """UPDATE comparisons SET status=%s, voided_at=now(), voided_by=%s, void_reason=%s
        WHERE id=%s AND status=%s RETURNING id""",
        (ComparisonStatus.VOIDED.value, actor_id, reason, comparison_id,
         ComparisonStatus.ACTIVE.value),
    ).fetchone()


def latest(conn, status, limit, offset):
    where = "WHERE c.status=%s" if status else ""
    args = (status, limit, offset) if status else (limit, offset)
    return conn.execute(
        f"""SELECT {SUMMARY}, a.code AS code_a, b.code AS code_b
        FROM comparisons c
        JOIN instruments a ON a.id=c.instrument_a
        JOIN instruments b ON b.id=c.instrument_b
        {where} ORDER BY c.seq DESC LIMIT %s OFFSET %s""",
        args,
    ).fetchall()
