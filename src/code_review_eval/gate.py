"""质量门禁：阈值否决 + 语义化退出码 + 历史趋势对比防退化。

工业级评测的落点是「结果能被程序化消费，作为质量否决项」：
1. 阈值否决：某指标低于阈值，判定不通过；
2. 退出码语义化：通过=0，未通过=1，便于接 CI；
3. 防退化：对比历史 run 的同一指标，识别是否比上次更差。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 退出码语义
EXIT_PASS = 0
EXIT_FAIL = 1

# 错误次数是上限。阈值 0 表示不能发生此类错误。
_LOWER_IS_BETTER = {"missed_critical_count", "false_positive_count", "failed"}


@dataclass
class GateResult:
    passed: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    exit_code: int = EXIT_PASS

    def to_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "checks": self.checks, "exit_code": self.exit_code}


class QualityGate:
    """对评测结果做阈值否决。

    错误次数不得超过上限，其余指标不得低于下限。
    指标缺失或任一后端不达标时，整体不通过。
    """

    def __init__(self, thresholds: dict[str, float]):
        # 例如 {"f1": 0.7, "missed_critical_count": 0}
        self.thresholds = thresholds

    def check(self, metrics_by_backend: dict[str, dict[str, float]]) -> GateResult:
        checks: list[dict[str, Any]] = []
        all_pass = True
        for backend, metrics in metrics_by_backend.items():
            for metric, threshold in self.thresholds.items():
                value = metrics.get(metric)
                upper = metric in _LOWER_IS_BETTER
                ok = value is not None and (value <= threshold if upper else value >= threshold)
                if not ok:
                    all_pass = False
                checks.append(
                    {
                        "backend": backend,
                        "metric": metric,
                        "value": value,
                        "operator": "<=" if upper else ">=",
                        "threshold": threshold,
                        "ok": ok,
                    }
                )
        return GateResult(passed=all_pass, checks=checks, exit_code=EXIT_PASS if all_pass else EXIT_FAIL)


def detect_regression(
    current: dict[str, float],
    previous: dict[str, float] | None,
    metric: str,
    tolerance: float = 0.02,
) -> dict[str, Any]:
    """对比历史，识别指标退化。

    错误数增加或其他指标下降超过 tolerance 时判定为退化。
    """
    if previous is None:
        return {"regressed": False, "metric": metric, "current": current.get(metric), "previous": None}
    prev_value = previous.get(metric)
    curr_value = current.get(metric)
    if prev_value is None or curr_value is None:
        return {"regressed": False, "metric": metric, "current": curr_value, "previous": prev_value}
    if metric in _LOWER_IS_BETTER:
        regressed = curr_value > prev_value + tolerance
    else:
        regressed = curr_value < prev_value - tolerance
    return {
        "regressed": regressed,
        "metric": metric,
        "current": curr_value,
        "previous": prev_value,
        "delta": round(curr_value - prev_value, 4),
    }
