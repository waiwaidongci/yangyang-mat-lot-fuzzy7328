"""仪器登记、校差比对入账与晚到作废的事务编排。"""
from psycopg.errors import UniqueViolation

from src.database import pool
from src.domain import calibration
from src.enums import ComparisonStatus, Verdict
from src.errors import Problem
from src.models import audit, comparisons, instruments, receipts, rechecks, reviews, runs

# 校差图是全局资源；签收读图与作废改图共用同一把咨询锁，形成确定的全局先后顺序，
# 配合 comparisons.seq 落实“签收与作废并发，以先入账的为准”。
GRAPH_LOCK = 82001


def register_instrument(data, actor_id):
    with pool.connection() as conn:
        if data.is_baseline and instruments.baseline(conn) is not None:
            raise Problem(409, "baseline_exists", "A baseline instrument is already registered.")
        try:
            item = instruments.insert(conn, data.code, data.is_baseline, actor_id)
        except UniqueViolation:
            raise Problem(409, "instrument_code_conflict", "That instrument code already exists.") from None
        audit.record(conn, actor_id, "instrument.registered", item["id"],
                     {"code": data.code, "is_baseline": data.is_baseline})
    return item


def list_instruments(limit, offset):
    with pool.connection() as conn:
        return instruments.latest(conn, limit, offset)


def _domain_edges(conn):
    return [
        calibration.Edge(
            a=row["code_a"], b=row["code_b"],
            reading_a=float(row["reading_a"]), reading_b=float(row["reading_b"]),
            tolerance=float(row["tolerance"]), comparison_id=row["comparison_id"],
        )
        for row in comparisons.active_edges(conn)
    ]


def _baseline_code(conn):
    baseline = instruments.baseline(conn)
    return baseline["code"] if baseline else None


def _approved_records(conn, run_id):
    run = runs.retrieve(conn, run_id)
    if run is None:
        raise Problem(404, "run_missing", "Run was not found.")
    review = reviews.retrieve(conn, run_id)
    if review is None or review["verdict"] != Verdict.APPROVE:
        raise Problem(409, "run_not_approved", "Sign-off requires an approved graded run.")
    return run["report"]["artifact"]["records"]


def add_comparison(data, actor_id):
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (GRAPH_LOCK,))
        instrument_a = instruments.by_code(conn, data.instrument_a, lock=True)
        instrument_b = instruments.by_code(conn, data.instrument_b, lock=True)
        if instrument_a is None or instrument_b is None:
            raise Problem(404, "instrument_missing", "Both instruments must be registered first.")
        try:
            row = comparisons.insert(
                conn, instrument_a["id"], instrument_b["id"],
                data.reading_a, data.reading_b, data.tolerance, actor_id,
            )
        except UniqueViolation:
            raise Problem(409, "comparison_pair_active",
                          "An active comparison already exists for this instrument pair.") from None
        audit.record(conn, actor_id, "comparison.recorded", row["id"],
                     {"seq": row["seq"], "instrument_a": data.instrument_a,
                      "instrument_b": data.instrument_b})
        return comparisons.retrieve(conn, row["id"])


def _bounds(conn, run_id, records):
    try:
        return calibration.grade_boundaries(records)
    except calibration.CalibrationError as error:
        raise Problem(422, "grade_boundary_unavailable", str(error)) from None


def _revalidate_accepted(conn, edges, baseline_code, actor_id, reason):
    """作废删边后重评所有已签收单据；原档保留，失去依据则补派一次复检。"""
    dispatched = []
    approved_runs = conn.execute(
        "SELECT DISTINCT run_id FROM acceptance_receipts WHERE status='accepted'"
    ).fetchall()
    for row in approved_runs:
        run_id = row["run_id"]
        records = _approved_records(conn, run_id)
        bounds = _bounds(conn, run_id, records)
        for receipt in receipts.accepted_for_run(conn, run_id):
            instrument = instruments.by_id(conn, receipt["instrument_id"])
            result = calibration.evaluate_coupon(
                receipt["coupon_id"], receipt["original_grade"], float(receipt["wet_reading"]),
                instrument["code"], edges, baseline_code, bounds,
            )
            if result["status"] == "blocked":
                order = rechecks.create(
                    conn, receipt["id"],
                    f"比对作废后原档失去依据（{result.get('reason_code', 'blocked')}）：{result['reason']}",
                    actor_id,
                )
                if order is not None:
                    audit.record(conn, actor_id, "recheck.dispatched", order["id"],
                                 {"receipt_id": str(receipt["id"]), "trigger": "comparison_void",
                                  "void_reason": reason})
                    dispatched.append(str(order["id"]))
    return dispatched


def void_comparison(comparison_id, data, actor_id):
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (GRAPH_LOCK,))
        comparison = comparisons.retrieve(conn, comparison_id, lock=True)
        if comparison is None:
            raise Problem(404, "comparison_missing", "Comparison was not found.")
        # 作废可重放：对已作废记录再次作废直接回显，不重复删边或派单。
        if comparison["status"] == ComparisonStatus.VOIDED:
            return {"comparison": comparison, "recheck_dispatched": []}
        removed = comparisons.mark_void(conn, comparison_id, actor_id, data.reason)
        if removed is None:
            raise Problem(409, "comparison_not_active", "The comparison is no longer active.")
        edges = _domain_edges(conn)
        baseline_code = _baseline_code(conn)
        dispatched = _revalidate_accepted(conn, edges, baseline_code, actor_id, data.reason)
        audit.record(conn, actor_id, "comparison.voided", comparison_id,
                     {"reason": data.reason, "rechecks": dispatched})
        return {"comparison": comparisons.retrieve(conn, comparison_id),
                "recheck_dispatched": dispatched}


def list_comparisons(status, limit, offset):
    with pool.connection() as conn:
        return comparisons.latest(conn, status.value if status else None, limit, offset)
