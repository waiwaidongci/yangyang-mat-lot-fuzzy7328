"""用内存仓储替身驱动服务层，验证签收/作废/复检的完整编排（无需 PostgreSQL）。"""
from decimal import Decimal
from uuid import uuid4

import pytest

from src.enums import AcceptanceStatus, ComparisonStatus, RecheckStatus, Verdict
from src.errors import Problem
from src.schemas.calibration import (
    AcceptanceInput,
    ComparisonInput,
    InstrumentInput,
    RecheckDispatch,
    RecheckResolve,
    VoidInput,
)
from src.services import acceptance
from src.services import calibration as svc


class Result:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeConn:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=()):
        # 咨询锁在内存实现里退化为空操作，串行化由单线程测试保证。
        if "pg_advisory_xact_lock" in sql:
            return Result([])
        if "SELECT DISTINCT run_id FROM acceptance_receipts" in sql:
            run_ids = {r["run_id"] for r in self.store.receipts.values()
                       if r["status"] == AcceptanceStatus.ACCEPTED.value}
            return Result([{"run_id": run_id} for run_id in run_ids])
        if "FROM recheck_orders WHERE receipt_id" in sql:
            receipt_id = args[0]
            rows = [r for r in self.store.rechecks.values() if r["receipt_id"] == receipt_id]
            return Result(sorted(rows, key=lambda r: str(r["created_at"])))
        return Result([])

    def commit(self):
        pass


class FakePool:
    def __init__(self, store):
        self.store = store

    def connection(self):
        return FakeConn(self.store)


class Store:
    def __init__(self):
        self.instruments = {}          # id -> row
        self.comparisons = {}          # id -> row
        self.receipts = {}             # id -> row
        self.rechecks = {}             # id -> row
        self.audit = []
        self._comparison_seq = 100
        self.run = None
        self.review = None


@pytest.fixture
def store(monkeypatch):
    state = Store()
    monkeypatch.setattr(svc, "pool", FakePool(state))
    monkeypatch.setattr(acceptance, "pool", FakePool(state))
    monkeypatch.setattr(svc, "instruments", FakeInstruments(state))
    monkeypatch.setattr(svc, "comparisons", FakeComparisons(state))
    monkeypatch.setattr(svc, "receipts", FakeReceipts(state))
    monkeypatch.setattr(svc, "rechecks", FakeRechecks(state))
    monkeypatch.setattr(svc, "runs", FakeRuns(state))
    monkeypatch.setattr(svc, "reviews", FakeReviews(state))
    monkeypatch.setattr(svc, "audit", FakeAudit(state))
    monkeypatch.setattr(acceptance, "instruments", svc.instruments)
    monkeypatch.setattr(acceptance, "receipts", svc.receipts)
    monkeypatch.setattr(acceptance, "rechecks", svc.rechecks)
    monkeypatch.setattr(acceptance, "audit", svc.audit)
    return state


class FakeInstruments:
    def __init__(self, state):
        self.state = state

    def baseline(self, conn):
        return next((row for row in self.state.instruments.values() if row["is_baseline"]), None)

    def insert(self, conn, code, is_baseline, actor):
        row = {"id": uuid4(), "code": code, "is_baseline": is_baseline,
               "created_by": actor, "created_at": "now"}
        self.state.instruments[row["id"]] = row
        return row

    def by_code(self, conn, code, lock=False):
        return next((row for row in self.state.instruments.values() if row["code"] == code), None)

    def by_id(self, conn, instrument_id):
        return self.state.instruments.get(instrument_id)

    def latest(self, conn, limit, offset):
        return list(self.state.instruments.values())[offset:offset + limit]


class FakeComparisons:
    def __init__(self, state):
        self.state = state

    def insert(self, conn, ia, ib, ra, rb, tol, actor):
        pair = {frozenset((ia, ib))}
        if any(c["status"] == ComparisonStatus.ACTIVE.value
               and frozenset((c["instrument_a"], c["instrument_b"])) in pair
               for c in self.state.comparisons.values()):
            from psycopg.errors import UniqueViolation
            raise UniqueViolation("duplicate pair")
        cid = len(self.state.comparisons) + 1
        self.state._comparison_seq += 1
        row = {"id": cid, "seq": self.state._comparison_seq, "instrument_a": ia,
               "instrument_b": ib, "reading_a": ra, "reading_b": rb, "tolerance": tol,
               "status": ComparisonStatus.ACTIVE.value, "void_reason": None,
               "created_at": "now", "voided_at": None, "created_by": actor}
        self.state.comparisons[cid] = row
        return row

    def retrieve(self, conn, cid, lock=False):
        row = self.state.comparisons.get(cid)
        if row is None:
            return None
        inst = self.state.instruments
        out = dict(row)
        out["code_a"] = next(i["code"] for i in inst.values() if i["id"] == row["instrument_a"])
        out["code_b"] = next(i["code"] for i in inst.values() if i["id"] == row["instrument_b"])
        return out

    def active_edges(self, conn):
        rows = []
        for c in self.state.comparisons.values():
            if c["status"] != ComparisonStatus.ACTIVE.value:
                continue
            inst = self.state.instruments
            rows.append({
                "comparison_id": c["id"], "instrument_a": c["instrument_a"],
                "instrument_b": c["instrument_b"],
                "code_a": next(i["code"] for i in inst.values() if i["id"] == c["instrument_a"]),
                "code_b": next(i["code"] for i in inst.values() if i["id"] == c["instrument_b"]),
                "reading_a": c["reading_a"], "reading_b": c["reading_b"], "tolerance": c["tolerance"],
            })
        return sorted(rows, key=lambda r: r["comparison_id"])

    def mark_void(self, conn, cid, actor, reason):
        row = self.state.comparisons.get(cid)
        if row is None or row["status"] != ComparisonStatus.ACTIVE.value:
            return None
        row["status"] = ComparisonStatus.VOIDED.value
        row["voided_at"] = "now"
        row["void_reason"] = reason
        return {"id": cid}

    def latest(self, conn, status, limit, offset):
        rows = list(self.state.comparisons.values())
        if status:
            rows = [r for r in rows if r["status"] == status]
        return rows[offset:offset + limit]


class FakeReceipts:
    def __init__(self, state):
        self.state = state

    def _key(self, run_id, coupon_id):
        return (str(run_id), coupon_id)

    def upsert(self, conn, run_id, coupon_id, instrument_id, wet, grade, status, reason, basis, actor):
        existing = next((r for r in self.state.receipts.values()
                         if self._key(r["run_id"], r["coupon_id"]) == self._key(run_id, coupon_id)), None)
        if existing:
            existing.update(instrument_id=instrument_id, wet_reading=wet, original_grade=grade,
                            status=status, reason=reason, basis=basis, updated_at="now2")
            return existing
        row = {"id": uuid4(), "run_id": run_id, "coupon_id": coupon_id,
               "instrument_id": instrument_id, "wet_reading": wet, "original_grade": grade,
               "status": status, "reason": reason, "basis": basis, "created_by": actor,
               "created_at": "now", "updated_at": "now"}
        self.state.receipts[row["id"]] = row
        return row

    def retrieve_for_coupon(self, conn, run_id, coupon_id, lock=False):
        return next((r for r in self.state.receipts.values()
                     if self._key(r["run_id"], r["coupon_id"]) == self._key(run_id, coupon_id)), None)

    def by_id(self, conn, receipt_id, lock=False):
        return self.state.receipts.get(receipt_id)

    def accepted_for_run(self, conn, run_id):
        return [r for r in self.state.receipts.values()
                if r["run_id"] == run_id and r["status"] == AcceptanceStatus.ACCEPTED.value]

    def list_for_run(self, conn, run_id, limit, offset):
        return [r for r in self.state.receipts.values() if r["run_id"] == run_id][offset:offset + limit]


class FakeRechecks:
    def __init__(self, state):
        self.state = state

    def open_for_receipt(self, conn, receipt_id):
        return next((r for r in self.state.rechecks.values()
                     if r["receipt_id"] == receipt_id and r["status"] == RecheckStatus.OPEN.value), None)

    def create(self, conn, receipt_id, reason, actor):
        if self.open_for_receipt(conn, receipt_id) is not None:
            return None
        row = {"id": uuid4(), "receipt_id": receipt_id, "status": RecheckStatus.OPEN.value,
               "reason": reason, "created_by": actor, "created_at": "now",
               "resolved_at": None, "resolution_note": None}
        self.state.rechecks[row["id"]] = row
        return row

    def retrieve(self, conn, recheck_id, lock=False):
        return self.state.rechecks.get(recheck_id)

    def resolve(self, conn, recheck_id, actor, note):
        row = self.state.rechecks.get(recheck_id)
        if row is None or row["status"] != RecheckStatus.OPEN.value:
            return None
        row["status"] = RecheckStatus.RESOLVED.value
        row["resolved_at"] = "now"
        row["resolution_note"] = note
        return {"id": recheck_id}

    def list_orders(self, conn, status, limit, offset):
        rows = list(self.state.rechecks.values())
        if status:
            rows = [r for r in rows if r["status"] == status]
        return rows[offset:offset + limit]


class FakeRuns:
    def __init__(self, state):
        self.state = state

    def retrieve(self, conn, run_id):
        return self.state.run


class FakeReviews:
    def __init__(self, state):
        self.state = state

    def retrieve(self, conn, run_id):
        return self.state.review


class FakeAudit:
    def __init__(self, state):
        self.state = state

    def record(self, conn, actor, action, resource, details):
        self.state.audit.append({"action": action, "resource": str(resource), "details": details})


RUN_ID = uuid4()
ACTOR = uuid4()


def seed_approved_run(store):
    store.run = {
        "id": RUN_ID, "state": "succeeded",
        "report": {"artifact": {"records": [
            {"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
            {"id": "c2", "texture_grade": 2, "wet_grip": 0.55},
            {"id": "c3", "texture_grade": 3, "wet_grip": 0.90},
        ]}},
    }
    store.review = {"verdict": Verdict.APPROVE, "note": "ok"}


def test_full_signoff_void_recheck_cycle(store):
    seed_approved_run(store)
    svc.register_instrument(InstrumentInput(code="base", is_baseline=True), ACTOR)
    svc.register_instrument(InstrumentInput(code="X1"), ACTOR)
    svc.register_instrument(InstrumentInput(code="Y1"), ACTOR)

    # base->X 高 0.10；X->Y 高 0.05。
    svc.add_comparison(
        ComparisonInput(instrument_a="base", instrument_b="X1",
                        reading_a=Decimal("0.40"), reading_b=Decimal("0.50"),
                        tolerance=Decimal("0.00")), ACTOR)
    c2 = svc.add_comparison(
        ComparisonInput(instrument_a="X1", instrument_b="Y1",
                        reading_a=Decimal("0.50"), reading_b=Decimal("0.55"),
                        tolerance=Decimal("0.00")), ACTOR)

    # Y 上读 0.70 -> 基准 0.55 -> 档2，与 c2 原判一致，签收成功。
    receipt = acceptance.accept(
        RUN_ID,
        AcceptanceInput(coupon_id="c2", instrument="Y1", wet_reading=Decimal("0.70")), ACTOR)
    assert receipt["status"] == AcceptanceStatus.ACCEPTED.value
    assert receipt["original_grade"] == 2

    # 未获批运行不能签收。
    store.review = {"verdict": Verdict.REJECT, "note": "no"}
    with pytest.raises(Problem) as exc:
        acceptance.accept(
            RUN_ID,
            AcceptanceInput(coupon_id="c1", instrument="Y1", wet_reading=Decimal("0.30")), ACTOR)
    assert exc.value.code == "run_not_approved"
    store.review = {"verdict": Verdict.APPROVE, "note": "ok"}

    # 仪器不可达的裁片直接停交。
    blocked = acceptance.accept(
        RUN_ID,
        AcceptanceInput(coupon_id="c1", instrument="base", wet_reading=Decimal("0.99")), ACTOR)
    # base 自身可达，但 0.99 指向档3，与原判档1不符 -> 跨档/错档停交。
    assert blocked["status"] == AcceptanceStatus.BLOCKED.value

    # 作废 X-Y 这条边，已签收的 c2 失去溯源 -> 自动补派且只派一张复检单。
    outcome = svc.void_comparison(c2["id"], VoidInput(reason="晚到的作废记录，比对无效"), ACTOR)
    assert len(outcome["recheck_dispatched"]) == 1
    readback = acceptance.readback(RUN_ID, "c2")
    assert readback["receipt"]["status"] == AcceptanceStatus.ACCEPTED.value  # 原档保留
    assert readback["open_recheck"] is not None
    assert readback["open_recheck"]["status"] == RecheckStatus.OPEN.value

    # 重试不重复派单。
    again = acceptance.dispatch_recheck(
        readback["receipt"]["id"], RecheckDispatch(reason="人工再次要求补派复检单"), ACTOR)
    assert again["id"] == readback["open_recheck"]["id"]
    open_orders = [r for r in store.rechecks.values() if r["status"] == RecheckStatus.OPEN.value]
    assert len(open_orders) == 1

    # 复检结论登记后单据关闭，回读能看到历史。
    resolved = acceptance.resolve_recheck(
        readback["open_recheck"]["id"], RecheckResolve(resolution_note="复测确认档2，维持原判"), ACTOR)
    assert resolved["status"] == RecheckStatus.RESOLVED.value
    final = acceptance.readback_by_id(readback["receipt"]["id"])
    assert final["open_recheck"] is None
    assert len(final["recheck_history"]) == 1

    # 已结单的复检再次登记结论必须被拒绝（回归：状态须按字符串比较）。
    with pytest.raises(Problem) as exc:
        acceptance.resolve_recheck(
            readback["open_recheck"]["id"],
            RecheckResolve(resolution_note="再次尝试结单应当失败"), ACTOR)
    assert exc.value.code == "recheck_closed"

    # 作废幂等：再次作废同一条不重复派单。
    repeat = svc.void_comparison(c2["id"], VoidInput(reason="重复提交的作废请求，应幂等处理"), ACTOR)
    assert repeat["recheck_dispatched"] == []


def test_duplicate_active_comparison_pair_rejected(store):
    seed_approved_run(store)
    svc.register_instrument(InstrumentInput(code="base", is_baseline=True), ACTOR)
    svc.register_instrument(InstrumentInput(code="X1"), ACTOR)
    svc.add_comparison(
        ComparisonInput(instrument_a="base", instrument_b="X1",
                        reading_a=Decimal("0.4"), reading_b=Decimal("0.5"),
                        tolerance=Decimal("0")), ACTOR)
    with pytest.raises(Problem) as exc:
        svc.add_comparison(
            ComparisonInput(instrument_a="X1", instrument_b="base",
                            reading_a=Decimal("0.41"), reading_b=Decimal("0.51"),
                            tolerance=Decimal("0")), ACTOR)
    assert exc.value.code == "comparison_pair_active"


def test_coupon_not_in_approved_run_rejected(store):
    seed_approved_run(store)
    svc.register_instrument(InstrumentInput(code="base", is_baseline=True), ACTOR)
    with pytest.raises(Problem) as exc:
        acceptance.accept(
            RUN_ID,
            AcceptanceInput(coupon_id="ghost", instrument="base", wet_reading=Decimal("0.3")), ACTOR)
    assert exc.value.code == "coupon_missing"
