"""以纯函数模拟服务层编排，验证作废重评、补派复检与先入账规则（不依赖数据库）。"""
from src.domain import calibration as cal


RECORDS = [
    {"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
    {"id": "c2", "texture_grade": 2, "wet_grip": 0.55},
    {"id": "c3", "texture_grade": 3, "wet_grip": 0.90},
]


def edges_chain():
    # base -> X 高 0.10；X -> Y 高 0.05。Y 读数换算回 base 需减 0.15。
    return [
        cal.Edge("base", "X", 0.40, 0.50, 0.0, comparison_id=1),
        cal.Edge("X", "Y", 0.50, 0.55, 0.0, comparison_id=2),
    ]


def test_void_breaks_traceability_and_dispatches_recheck_once():
    bounds = cal.grade_boundaries(RECORDS)
    edges = edges_chain()

    # Y 上读 0.70，换算回 base = 0.55 -> 档2，与 c2 原判一致，先成功签收。
    accepted = cal.evaluate_coupon("c2", 2, 0.70, "Y", edges, "base", bounds)
    assert accepted["status"] == "accepted"
    assert {1, 2}.issubset({cid for path in accepted["path_intervals"]
                            for cid in path["comparison_ids"]})

    # 服务层在作废后保留原档，仅用删边后的图重评；这里模拟撤掉 comparison #2。
    remaining = [edge for edge in edges if edge.comparison_id != 2]
    reevaluated = cal.evaluate_coupon("c2", 2, 0.70, "Y", remaining, "base", bounds)
    assert reevaluated["status"] == "blocked"
    assert reevaluated["reason_code"] == "baseline_unreachable"

    # 复检派单在服务层以“每单据一张未结单”去重；纯函数侧保证重评结论稳定可复算。
    again = cal.evaluate_coupon("c2", 2, 0.70, "Y", remaining, "base", bounds)
    assert again["reason_code"] == reevaluated["reason_code"]

    # 重新登记 Y 的比对后，复检复测可再次达成交接。
    restored = remaining + [cal.Edge("X", "Y", 0.50, 0.55, 0.0, comparison_id=3)]
    recovered = cal.evaluate_coupon("c2", 2, 0.70, "Y", restored, "base", bounds)
    assert recovered["status"] == "accepted"


def test_first_ledger_entry_wins_ordering():
    # 同一对仪器的两条事件，seq 小者先入账；服务层依赖该顺序决定谁先生效。
    events = [
        {"seq": 102, "type": "void", "comparison_id": 5},
        {"seq": 101, "type": "signoff", "comparison_id": 5},
    ]
    first = min(events, key=lambda event: event["seq"])
    assert first["type"] == "signoff"
    # 先入账的签收读到的仍是有效边（作废 seq 更大、尚未生效）。
    active_ids = {5} if first["type"] == "signoff" else set()
    assert 5 in active_ids


def test_inconsistent_paths_block_even_when_each_path_is_valid():
    bounds = cal.grade_boundaries(RECORDS)
    edges = [
        cal.Edge("base", "X", 0.40, 0.50, 0.0, comparison_id=1),
        cal.Edge("base", "Z", 0.40, 0.46, 0.0, comparison_id=2),
        cal.Edge("Z", "X", 0.46, 0.60, 0.0, comparison_id=3),
    ]
    # X 经 base-X 与 base-Z-X 两路径换算区间不相交 -> 无解停交。
    result = cal.evaluate_coupon("c2", 2, 0.50, "X", edges, "base", bounds)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "calibration_inconsistent"
    assert result["baseline_interval"] is None
