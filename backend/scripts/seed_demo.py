"""Create the three local accounts and deterministic observations once."""
import json

from src.config import settings
from src.database import pool
from src.domain.contract import SAMPLE_FILE
from src.domain.fixture import sample_rows
from src.enums import Role
from src.models import comparisons, datasets, instruments, users
from src.schemas.calibration import ComparisonInput, InstrumentInput
from src.schemas.datasets import DatasetInput
from src.security import password_digest
from src.services.datasets import prepare


def seed():
    if len(settings.demo_password) < 12:
        raise RuntimeError("Set DEMO_PASSWORD before seeding.")
    rows, checksum = prepare(DatasetInput(name=SAMPLE_FILE, rows=sample_rows()))
    with pool.connection() as conn:
        for role in Role:
            if users.by_username(conn, role.value) is None:
                users.insert(conn, role.value, role.value, password_digest(settings.demo_password))
        reviewer_id = users.by_username(conn, Role.REVIEWER.value)["id"]
        datasets.insert(conn, SAMPLE_FILE, checksum, rows, None)
        _seed_calibration(conn, reviewer_id)
        return conn.execute(
            "SELECT (SELECT count(*) FROM users) AS users, (SELECT count(*) FROM datasets) AS datasets, "
            "(SELECT count(*) FROM instruments) AS instruments, "
            "(SELECT count(*) FROM comparisons) AS comparisons"
        ).fetchone()


def _seed_calibration(conn, reviewer_id):
    """一条 base -> X1 -> Y1 的湿摩擦校差链，幂等且只在缺失时补齐。"""
    if instruments.by_code(conn, "base") is not None:
        return
    base = instruments.insert(conn, InstrumentInput(code="base", is_baseline=True).code, True, reviewer_id)
    x1 = instruments.insert(conn, InstrumentInput(code="X1").code, False, reviewer_id)
    y1 = instruments.insert(conn, InstrumentInput(code="Y1").code, False, reviewer_id)
    chain = (
        ComparisonInput(instrument_a="base", instrument_b="X1",
                        reading_a=0.40, reading_b=0.50, tolerance=0.01),
        ComparisonInput(instrument_a="X1", instrument_b="Y1",
                        reading_a=0.50, reading_b=0.55, tolerance=0.01),
    )
    code_to_id = {row["code"]: row["id"] for row in (base, x1, y1)}
    for item in chain:
        comparisons.insert(
            conn, code_to_id[item.instrument_a], code_to_id[item.instrument_b],
            item.reading_a, item.reading_b, item.tolerance, reviewer_id,
        )


if __name__ == "__main__":
    pool.open(wait=True)
    try:
        print(json.dumps(seed()))
    finally:
        pool.close()
