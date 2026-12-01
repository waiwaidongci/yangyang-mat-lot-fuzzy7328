"""复核台签收与校差链的纯函数判定测试（不依赖数据库）。"""
import pytest

from src.domain import calibration as cal


def make_edge(a, b, ra, rb, tol=0.0, cid=None):
    return cal.Edge(a, b, ra, rb, tol, cid)


def test_offset_interval_is_directed_difference_plus_tolerance():
    assert cal.offset_interval(0.50, 0.54, 0.01) == (0.03, 0.05)


def test_reverse_edge_negates_interval():
    edge = make_edge("A", "B", 0.50, 0.54, 0.01)
    graph = cal.build_adjacency([edge])
    # A->B: (0.03,0.05)，反向 B->A 取负并交换上下界。
    assert graph["A"]["B"][0][1] == (0.03, 0.05)
    assert graph["B"]["A"][0][1] == (-0.05, -0.03)


def test_path_accumulation_to_baseline():
    # base -> X 校差 +0.10，X -> Y 校差 +0.05；Y 到 base 反向累计 -0.15。
    edges = [make_edge("base", "X", 0.40, 0.50, cid=1),
             make_edge("X", "Y", 0.50, 0.55, cid=2)]
    graph = cal.build_adjacency(edges)
    paths = cal.reference_paths(graph, "Y", "base")
    assert len(paths) == 1
    interval, edge_ids = paths[0]
    assert interval == (-0.15, -0.15)
    assert set(edge_ids) == {1, 2}


def test_baseline_to_baseline_is_zero_path():
    graph = cal.build_adjacency([make_edge("base", "X", 0.4, 0.5)])
    assert cal.reference_paths(graph, "base", "base") == [((0.0, 0.0), ())]


def test_unreachable_instrument_returns_no_path():
    graph = cal.build_adjacency([make_edge("A", "B", 0.4, 0.5)])
    assert cal.reference_paths(graph, "C", "A") == []
    assert cal.reference_paths(graph, "B", "isolated") == []


def test_multiple_paths_must_share_common_intersection():
    # Y 经两条路径到 base：一条累计 -0.10，另一条 -0.20，无交集即无解。
    edges = [
        make_edge("base", "Y", 0.40, 0.50),       # base->Y +0.10
        make_edge("base", "X", 0.40, 0.45),       # base->X +0.05
        make_edge("X", "Y", 0.45, 0.60),          # X->Y +0.15，base->Y 累计 +0.20
    ]
    graph = cal.build_adjacency(edges)
    paths = cal.reference_paths(graph, "Y", "base")
    assert len(paths) == 2
    shifted = [(0.55 + low, 0.55 + high) for (low, high), _ in paths]
    assert cal.intersect(shifted) is None


def test_consistent_paths_intersect_and_resolve_single_grade():
    edges = [make_edge("base", "X", 0.40, 0.50, 0.0),
             make_edge("base", "Y", 0.40, 0.60, 0.0),
             make_edge("X", "Y", 0.50, 0.60, 0.0)]
    graph = cal.build_adjacency(edges)
    paths = cal.reference_paths(graph, "Y", "base")
    shifted = [(0.60 + low, 0.60 + high) for (low, high), _ in paths]
    common = cal.intersect(shifted)
    assert common == (0.40, 0.40)


def test_grade_boundaries_use_adjacent_midpoints():
    records = [
        {"id": "a", "texture_grade": 1, "wet_grip": 0.20},
        {"id": "b", "texture_grade": 1, "wet_grip": 0.30},
        {"id": "c", "texture_grade": 2, "wet_grip": 0.50},
        {"id": "d", "texture_grade": 2, "wet_grip": 0.60},
        {"id": "e", "texture_grade": 3, "wet_grip": 0.90},
    ]
    bounds = cal.grade_boundaries(records)
    grades = [grade for grade, _, _ in bounds]
    assert grades == [1, 2, 3]
    # 档1均值0.25、档2均值0.55 -> 切点0.40；档2均值0.55、档3均值0.9 -> 切点0.725。
    assert bounds[0][1:] == (0.0, 0.4)
    assert bounds[1][1:] == (0.4, 0.725)
    assert bounds[2][1:] == (0.725, float("inf"))
    assert cal.grade_for(bounds, 0.40) == 2  # 切点归入较高档
    assert cal.grade_for(bounds, 0.39) == 1


def test_non_monotonic_grade_means_rejected():
    records = [
        {"id": "a", "texture_grade": 1, "wet_grip": 0.80},
        {"id": "b", "texture_grade": 2, "wet_grip": 0.20},
    ]
    with pytest.raises(cal.CalibrationError):
        cal.grade_boundaries(records)


def test_evaluate_accepts_when_unique_grade_matches_original():
    records = [
        {"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
        {"id": "c2", "texture_grade": 2, "wet_grip": 0.55},
        {"id": "c3", "texture_grade": 3, "wet_grip": 0.90},
    ]
    bounds = cal.grade_boundaries(records)
    # 在 X 上测得 0.55，X 比 base 高 0.10，换算回 base 为 0.45，落在档2。
    edges = [make_edge("base", "X", 0.40, 0.50)]
    result = cal.evaluate_coupon("c2", 2, 0.55, "X", edges, "base", bounds)
    assert result["status"] == "accepted"
    assert result["resolved_grade"] == 2
    assert result["baseline_interval"] == (0.45, 0.45)


def test_evaluate_blocks_when_unreachable():
    records = [{"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
               {"id": "c2", "texture_grade": 2, "wet_grip": 0.55}]
    bounds = cal.grade_boundaries(records)
    result = cal.evaluate_coupon("c1", 1, 0.30, "isolated",
                                 [make_edge("base", "X", 0.4, 0.5)], "base", bounds)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "baseline_unreachable"


def test_evaluate_blocks_when_no_baseline():
    bounds = [(1, 0.0, 0.4), (2, 0.4, float("inf"))]
    result = cal.evaluate_coupon("c1", 1, 0.30, "X", [], None, bounds)
    assert result["reason_code"] == "baseline_unreachable"


def test_evaluate_blocks_on_cross_grade_interval():
    # 切点 0.4；换算区间 [0.38,0.42] 同时覆盖档1和档2 -> 跨档停交。
    records = [{"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
               {"id": "c2", "texture_grade": 2, "wet_grip": 0.55}]
    bounds = cal.grade_boundaries(records)
    edges = [make_edge("base", "X", 0.40, 0.44, tol=0.02)]  # base->X: [0.02,0.06]
    # X 读数 0.44，换算回 base: 0.44 + [-0.06,-0.02] = [0.38,0.42]
    result = cal.evaluate_coupon("c1", 1, 0.44, "X", edges, "base", bounds)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "cross_grade"
    assert result["grades_spanned"] == [1, 2]


def test_evaluate_blocks_on_grade_mismatch():
    records = [{"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
               {"id": "c2", "texture_grade": 2, "wet_grip": 0.55}]
    bounds = cal.grade_boundaries(records)
    edges = [make_edge("base", "X", 0.40, 0.50)]  # X 比 base 高 0.10
    # 原判档1，但 X 读数 0.55 换算回 base=0.45 -> 唯一指向档2，与原判不一致。
    result = cal.evaluate_coupon("c1", 1, 0.55, "X", edges, "base", bounds)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "grade_mismatch"
    assert result["resolved_grade"] == 2


def test_void_edge_makes_coupon_unreachable_then_restored():
    records = [{"id": "c1", "texture_grade": 1, "wet_grip": 0.25},
               {"id": "c2", "texture_grade": 2, "wet_grip": 0.55}]
    bounds = cal.grade_boundaries(records)
    edge = make_edge("base", "X", 0.40, 0.50, cid=7)
    good = cal.evaluate_coupon("c1", 1, 0.30, "X", [edge], "base", bounds)
    assert good["status"] == "accepted"
    # 作废即删边：图里只剩 base，X 不可达。
    voided = cal.evaluate_coupon("c1", 1, 0.30, "X", [], "base", bounds)
    assert voided["reason_code"] == "baseline_unreachable"
    # 重新登记比对后恢复交接。
    restored = cal.evaluate_coupon("c1", 1, 0.30, "X",
                                   [make_edge("base", "X", 0.40, 0.50, cid=9)], "base", bounds)
    assert restored["status"] == "accepted"


def test_edge_rejects_self_comparison_and_bad_readings():
    with pytest.raises(cal.CalibrationError):
        cal.Edge("A", "A", 0.4, 0.4, 0.0)
    with pytest.raises(cal.CalibrationError):
        cal.Edge("A", "B", 0.0, 0.4, 0.0)
    with pytest.raises(cal.CalibrationError):
        cal.Edge("A", "B", 0.4, 0.4, tolerance=-0.01)
