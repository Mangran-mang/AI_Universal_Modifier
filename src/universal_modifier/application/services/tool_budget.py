"""限制单个任务内的模型工具调用次数和重复尝试。"""

from universal_modifier.domain.models.tool_outcome import ToolError, ToolStatus

MAX_CALLS_PER_TASK = 40
MAX_SCAN_CALLS_PER_TASK = 12
REPEAT_FAILURE_LIMIT = 3
SCAN_TOOL_NAMES = frozenset({"scan_game_value", "refine_scan", "read_scan"})


class ToolBudget:
    """按任务统计工具调用，超过预算时抛出带下一步建议的错误。"""

    def __init__(
        self,
        max_calls: int = MAX_CALLS_PER_TASK,
        max_scan_calls: int = MAX_SCAN_CALLS_PER_TASK,
        repeat_failure_limit: int = REPEAT_FAILURE_LIMIT,
    ) -> None:
        """保存各项上限并开始一个空任务，初始化后返回空。"""
        self._max_calls = max_calls
        self._max_scan_calls = max_scan_calls
        self._repeat_failure_limit = repeat_failure_limit
        self._calls = 0
        self._scan_calls = 0
        self._failures: dict[tuple[str, str], int] = {}

    def begin_task(self) -> None:
        """清空上一个任务的计数，完成后返回空。"""
        self._calls = 0
        self._scan_calls = 0
        self._failures.clear()

    def consume(self, tool_name: str, signature: str = "") -> None:
        """在调用工具前记账，超限时抛出预算错误。"""
        self._calls += 1
        if self._calls > self._max_calls:
            raise ToolError(
                ToolStatus.BUDGET_EXCEEDED,
                f"本次任务已经调用工具 {self._max_calls} 次，超过上限",
                "请告诉玩家这次先停在这里，换一个新的思路或开始新任务再继续",
            )
        if tool_name in SCAN_TOOL_NAMES:
            self._scan_calls += 1
            if self._scan_calls > self._max_scan_calls:
                raise ToolError(
                    ToolStatus.BUDGET_EXCEEDED,
                    f"本次任务已经扫描 {self._max_scan_calls} 次，超过上限",
                    "请停止扫描，告诉玩家这个数值暂时定位不到，需要换一个更独特的数值或稍后再试",
                )
        failures = self._failures.get((tool_name, signature), 0)
        if failures >= self._repeat_failure_limit:
            raise ToolError(
                ToolStatus.BUDGET_EXCEEDED,
                f"{tool_name} 用相同输入连续失败 {failures} 次，已暂停",
                "请不要再重复同样的调用，改为让玩家改变游戏内数值后提供新值",
            )

    def settle(self, tool_name: str, signature: str, succeeded: bool) -> None:
        """记录一次调用结果，成功后清除该输入的失败计数。"""
        key = (tool_name, signature)
        if succeeded:
            self._failures.pop(key, None)
            return
        self._failures[key] = self._failures.get(key, 0) + 1
