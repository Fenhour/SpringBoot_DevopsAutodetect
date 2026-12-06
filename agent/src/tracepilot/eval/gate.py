from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

Z95 = 1.96
Verdict = Literal["PASS", "BLOCK", "WARN"]


def wilson_interval(passes: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = passes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return max(0.0, center - margin), min(1.0, center + margin)


def two_proportion_significant(
    baseline_passes: int, baseline_n: int, current_passes: int, current_n: int,
    z: float = Z95,
) -> bool:
    if baseline_n <= 0 or current_n <= 0:
        return False
    p1 = baseline_passes / baseline_n
    p2 = current_passes / current_n
    pooled = (baseline_passes + current_passes) / (baseline_n + current_n)
    se = math.sqrt(pooled * (1 - pooled) * (1 / baseline_n + 1 / current_n))
    if se == 0:
        return p2 < p1
    return (p1 - p2) / se > z


@dataclass
class CaseResult:
    case_id: str
    kind: str
    passes: int
    n: int
    threshold: float = 0.67
    baseline_passes: int | None = None
    baseline_n: int | None = None

    @property
    def rate(self) -> float:
        return self.passes / self.n if self.n else 0.0


def classify_case(r: CaseResult, z: float = Z95) -> tuple[Verdict, str]:
    if r.kind == "deterministic":
        if r.passes < r.n:
            return "BLOCK", f"确定性用例失败 {r.passes}/{r.n}"
        return "PASS", "确定性用例全过"

    lo, hi = wilson_interval(r.passes, r.n, z)
    if r.kind == "style":
        if hi < r.threshold:
            return "WARN", f"主观质量置信偏低（CI 上界 {hi:.2f} < {r.threshold}）"
        return "PASS", f"主观质量未见显著问题（CI [{lo:.2f}, {hi:.2f}]）"

    if hi < r.threshold:
        return "BLOCK", f"置信低于阈值：CI 上界 {hi:.2f} < {r.threshold}"
    if (r.baseline_passes is not None and r.baseline_n is not None
            and r.rate < r.baseline_passes / r.baseline_n
            and two_proportion_significant(
                r.baseline_passes, r.baseline_n, r.passes, r.n, z)):
        return "BLOCK", (f"相对基线显著回归：{r.baseline_passes}/{r.baseline_n}"
                         f" -> {r.passes}/{r.n}")
    return "PASS", f"未达显著回归（CI [{lo:.2f}, {hi:.2f}]）"
