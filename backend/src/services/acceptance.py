"""复核台裁片签收与复检的事务编排。"""
from src.database import pool
from src.domain import calibration
from src.enums import RecheckStatus
from src.errors import Problem
from src.models import audit, instruments, receipts, rechecks
from src.services.calibration import GRAPH_LOCK, _approved_records, _baseline_code, _bounds, _domain_edges


def _coupon_record(records, coupon_id):
    for row in records:
        if row["id"] == coupon_id:
            return row
    return None


def accept(run_id, data, actor_id):
    with pool.connection() as conn:
        # 与作废共用一把锁，保证“先入账为准”：作废未提交时签收等待，反之亦然。
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (GRAPH_LOCK,))
        records = _approved_records(conn, run_id)
        coupon = _coupon_record(records, data.coupon_id)
        if coupon is None:
            raise Problem(404, "coupon_missing",
                          "The coupon is not part of this approved graded run.")
        instrument = instruments.by_code(conn, data.instrument, lock=True)
        if instrument is None:
            raise Problem(404, "instrument_missing", "The measuring instrument is not registered.")

        edges = _domain_edges(conn)
        baseline_code = _baseline_code(conn)
        bounds = _bounds(conn, run_id, records)
        result = calibration.evaluate_coupon(
            data.coupon_id, coupon["texture_grade"], float(data.wet_reading),
            data.instrument, edges, baseline_code, bounds,
        )
        receipt = receipts.upsert(
            conn, run_id, data.coupon_id, instrument["id"], data.wet_reading,
            result["original_grade"], result["status"], result["reason"], result, actor_id,
        )
        audit.record(conn, actor_id, f"receipt.{result['status']}", receipt["id"],
                     {"run_id": str(run_id), "coupon_id": data.coupon_id,
                      "reason_code": result.get("reason_code", "accepted")})
        return receipt


def _full_readback(conn, receipt_id):
    receipt = receipts.by_id(conn, receipt_id)
    if receipt is None:
        raise Problem(404, "receipt_missing", "Acceptance receipt was not found.")
    history = conn.execute(
        "SELECT * FROM recheck_orders WHERE receipt_id=%s ORDER BY created_at", (receipt_id,),
    ).fetchall()
    open_order = next((item for item in history if item["status"] == RecheckStatus.OPEN.value), None)
    return {
        "receipt": receipt,
        "original_grade": receipt["original_grade"],
        "open_recheck": open_order,
        "recheck_history": history,
    }


def readback(run_id, coupon_id):
    with pool.connection() as conn:
        receipt = receipts.retrieve_for_coupon(conn, run_id, coupon_id)
        if receipt is None:
            raise Problem(404, "receipt_missing", "No acceptance receipt exists for this coupon.")
        return _full_readback(conn, receipt["id"])


def readback_by_id(receipt_id):
    with pool.connection() as conn:
        return _full_readback(conn, receipt_id)


def list_receipts(run_id, limit, offset):
    with pool.connection() as conn:
        # 确认运行存在，避免对未知 run 静默返回空页。
        if runs_exists(conn, run_id) is False:
            raise Problem(404, "run_missing", "Run was not found.")
        return receipts.list_for_run(conn, run_id, limit, offset)


def runs_exists(conn, run_id):
    return conn.execute("SELECT 1 FROM runs WHERE id=%s", (run_id,)).fetchone() is not None


def dispatch_recheck(receipt_id, data, actor_id):
    with pool.connection() as conn:
        receipt = receipts.by_id(conn, receipt_id, lock=True)
        if receipt is None:
            raise Problem(404, "receipt_missing", "Acceptance receipt was not found.")
        # 幂等：已有未结复检单时直接回读，绝不重复派单。
        existing = rechecks.open_for_receipt(conn, receipt_id)
        if existing is not None:
            return existing
        order = rechecks.create(conn, receipt_id, data.reason, actor_id)
        if order is None:  # 并发下唯一索引兜底。
            return rechecks.open_for_receipt(conn, receipt_id)
        audit.record(conn, actor_id, "recheck.dispatched", order["id"],
                     {"receipt_id": str(receipt_id), "trigger": "manual"})
        return order


def resolve_recheck(recheck_id, data, actor_id):
    with pool.connection() as conn:
        order = rechecks.retrieve(conn, recheck_id, lock=True)
        if order is None:
            raise Problem(404, "recheck_missing", "Recheck order was not found.")
        if order["status"] != RecheckStatus.OPEN.value:
            raise Problem(409, "recheck_closed", "The recheck order is already resolved.")
        rechecks.resolve(conn, recheck_id, actor_id, data.resolution_note)
        audit.record(conn, actor_id, "recheck.resolved", recheck_id, {})
        return rechecks.retrieve(conn, recheck_id)


def list_rechecks(status, limit, offset):
    with pool.connection() as conn:
        return rechecks.list_orders(conn, status.value if status else None, limit, offset)
