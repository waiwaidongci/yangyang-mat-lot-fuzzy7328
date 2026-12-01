"""湿摩擦校差链与复核台签收的纯函数判定。

业务规则（裁片复核台）：

* 复核台只对“已获批分档”里的裁片签收，裁片原判档位来自已通过审核的运行产物。
* 同一裁片在两台仪器上量湿摩擦，两个读数之差给出一次校差；叠加测量允差后形成
  校差区间（有向，方向为 a -> b）。
* 仪器之间的有效比对构成一张无向图，基准仪是图的根；只有能沿有效比对连到基准仪
  的仪器才具备溯源资格。
* 沿每条路径把校差区间累加，可得到“本仪器读数换算到基准仪”的累计区间；多条路径
  的累计区间必须存在公共交集，否则视为校差无解。
* 换算到基准仪的区间必须唯一落在同一档：区间不跨档、且该档与原判档一致，裁片才
  能交接；连不到基准仪、跨档、无解或与原判档不一致一律停交。
* 晚到的作废记录撤掉对应比对（图中删边）后重新评估；已签收的单据保留原档，一旦
  原档失去依据就补派复检，且重试不重复派单。

本模块不接触数据库或框架，便于以普通 pytest 用例穷举边界。
"""
from dataclasses import dataclass

from src.domain.numeric import number


# 路径数设上限，避免在稠密图上做指数级枚举；真实仪器台数远小于该值。
MAX_PATHS = 256


class CalibrationError(ValueError):
    """输入无法构成有效校差判定（例如自比、读数越界、路径爆炸）。"""


@dataclass(frozen=True)
class Edge:
    """一次有效比对：在 a、b 两台仪器上对同一裁片量得的湿摩擦读数与允差。"""
    a: str
    b: str
    reading_a: float
    reading_b: float
    tolerance: float
    comparison_id: int | None = None

    def __post_init__(self):
        if self.a == self.b:
            raise CalibrationError("A comparison needs two distinct instruments.")
        if self.reading_a <= 0 or self.reading_b <= 0 or self.tolerance < 0:
            raise CalibrationError("Readings must be positive and tolerance non-negative.")

    def interval(self):
        """a -> b 的校差区间：r_b - r_a ± tolerance。"""
        delta = self.reading_b - self.reading_a
        return (number(delta - self.tolerance), number(delta + self.tolerance))


def offset_interval(reading_a, reading_b, tolerance):
    """对外暴露的单点校差区间计算，保持与 Edge 同一口径。"""
    return Edge("a", "b", reading_a, reading_b, tolerance).interval()


def build_adjacency(edges):
    """把无向比对边展开成双向邻接表，并保存各自方向上的校差区间。"""
    graph: dict[str, dict[str, list[tuple[int | None, tuple[float, float]]]]] = {}
    for edge in edges:
        low, high = edge.interval()
        graph.setdefault(edge.a, {}).setdefault(edge.b, []).append((edge.comparison_id, (low, high)))
        graph.setdefault(edge.b, {}).setdefault(edge.a, []).append(
            (edge.comparison_id, (number(-high), number(-low)))
        )
    return graph


def _sum_intervals(intervals):
    low = sum(item[0] for item in intervals)
    high = sum(item[1] for item in intervals)
    return (number(low), number(high))


def reference_paths(graph, source, baseline):
    """枚举 source 到基准仪的全部简单路径，返回每条路径的 (累计区间, 途经比对ID)。"""
    if source == baseline:
        return [((0.0, 0.0), ())]
    if source not in graph or baseline not in graph:
        return []
    results: list[tuple[tuple[float, float], tuple]] = []

    def walk(node, visited, intervals, edge_ids):
        if len(results) >= MAX_PATHS:
            raise CalibrationError("Too many calibration paths; simplify the comparison graph.")
        for neighbor, options in graph[node].items():
            if neighbor in visited:
                continue
            for comparison_id, interval in options:
                next_intervals = intervals + [interval]
                next_ids = edge_ids + ((comparison_id,) if comparison_id is not None else ())
                if neighbor == baseline:
                    results.append((_sum_intervals(next_intervals), tuple(next_ids)))
                else:
                    walk(neighbor, visited | {neighbor}, next_intervals, next_ids)

    walk(source, {source}, [], ())
    return results


def intersect(intervals):
    """一组区间的公共交集；无公共交集时返回 None。"""
    if not intervals:
        return None
    low = max(item[0] for item in intervals)
    high = min(item[1] for item in intervals)
    if low > high:
        return None
    return (number(low), number(high))


def grade_boundaries(records, grade_field="texture_grade", value_field="wet_grip"):
    """从已获批产物里按档位均值的相邻中点推导湿摩擦分档切点。

    返回按档位升序的 (grade, lower, upper) 列表，最低档下界为 0、最高档上界为 +inf。
    档位必须按湿摩擦均值单调，否则数据本身无法支持签收。
    """
    grouped: dict[int, list[float]] = {}
    for row in records:
        grouped.setdefault(int(row[grade_field]), []).append(float(row[value_field]))
    if len(grouped) < 2:
        raise CalibrationError("Approved records must cover at least two grades.")
    means = sorted((grade, sum(values) / len(values)) for grade, values in grouped.items())
    ordered = [grade for grade, _ in means]
    if ordered != list(range(ordered[0], ordered[0] + len(ordered))):
        raise CalibrationError("Grade labels must be consecutive integers.")
    means_by_grade = dict(means)
    if list(means_by_grade.values()) != sorted(means_by_grade.values()):
        raise CalibrationError("Wet-friction means must increase with grade; ordering is ambiguous.")
    cuts = [
        number((means[i][1] + means[i + 1][1]) / 2)
        for i in range(len(means) - 1)
    ]
    bounds = []
    for index, (grade, _mean) in enumerate(means):
        lower = 0.0 if index == 0 else cuts[index - 1]
        upper = float("inf") if index == len(means) - 1 else cuts[index]
        bounds.append((grade, lower, upper))
    return bounds


def grade_for(bounds, value):
    """把一个基准仪口径的湿摩擦值映射到档位；落在切点上归入较高档。

    仅与各档下界比较，避免对经过均值/中点运算的上界做浮点相等判断；
    最低档含其下界，其余档严格高于下界才算进入。
    """
    resolved = bounds[0][0]
    for grade, lower, _upper in bounds[1:]:
        if value >= lower:
            resolved = grade
    return resolved


def grades_spanned(bounds, interval):
    """基准口径区间覆盖到的全部档位；区间不含任何合法档时返回空列表。"""
    low, high = interval
    return [grade for grade, bound_low, bound_high in bounds
            if high >= bound_low and low <= bound_high]


def evaluate_coupon(coupon_id, original_grade, wet_reading, instrument_code,
                    edges, baseline_code, bounds):
    """对一张裁片执行完整签收判定，返回可直接落库的结论字典。"""
    graph = build_adjacency(edges)
    base = {
        "coupon_id": coupon_id,
        "original_grade": int(original_grade),
        "instrument": instrument_code,
        "wet_reading": number(wet_reading),
        "baseline": baseline_code,
    }
    if baseline_code is None or baseline_code not in graph:
        return blocked(base, "baseline_unreachable", "没有可作为溯源根的基准仪。")
    if instrument_code not in graph:
        return blocked(base, "baseline_unreachable", "该仪器没有任何有效比对，连不到基准仪。")

    paths = reference_paths(graph, instrument_code, baseline_code)
    if not paths:
        return blocked(base, "baseline_unreachable", "有效比对图中不存在通向基准仪的路径。")

    # 基准口径区间 = 本仪器读数 + 每条路径的累计校差区间，再取公共交集。
    shifted = [
        (number(wet_reading + interval[0]), number(wet_reading + interval[1]))
        for interval, _edge_ids in paths
    ]
    common = intersect(shifted)
    basis = {
        **base,
        "path_count": len(paths),
        "path_intervals": [{"interval": interval, "comparison_ids": list(edge_ids)}
                           for interval, edge_ids in paths],
        "baseline_interval": common,
    }
    if common is None:
        return blocked(basis, "calibration_inconsistent",
                       "多条校差路径的基准口径区间没有公共交集，校差无解，停交。")

    spanned = grades_spanned(bounds, common)
    basis["grades_spanned"] = spanned
    if len(spanned) != 1:
        return blocked(basis, "cross_grade", "基准口径区间跨档，无法唯一指向同一档，停交。")

    target_grade = spanned[0]
    basis["resolved_grade"] = target_grade
    if target_grade != int(original_grade):
        return blocked(basis, "grade_mismatch",
                       f"唯一指向第 {target_grade} 档，与原判第 {original_grade} 档不一致，停交。")
    return {
        **basis,
        "status": "accepted",
        "reason": "相容校差唯一指向原判档，准予交接。",
    }


def blocked(basis, reason_code, detail):
    return {**basis, "status": "blocked", "reason": detail, "reason_code": reason_code}
