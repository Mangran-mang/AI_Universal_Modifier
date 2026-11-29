"""工具调用预算与重复失败拦截的单元测试。"""

import unittest

from universal_modifier.application.services.tool_budget import ToolBudget
from universal_modifier.domain.models.tool_outcome import ToolError, ToolStatus


class ToolBudgetTest(unittest.TestCase):
    """验证任务内的调用上限、扫描上限和重复失败拦截。"""

    def test_total_calls_are_capped(self) -> None:
        """检查超过单任务调用上限时抛出预算错误，并返回空。"""
        budget = ToolBudget(max_calls=2)
        budget.consume("list_modifiers")
        budget.consume("list_modifiers")
        with self.assertRaises(ToolError) as context:
            budget.consume("list_modifiers")
        self.assertIs(context.exception.status, ToolStatus.BUDGET_EXCEEDED)

    def test_scan_calls_have_their_own_cap(self) -> None:
        """检查扫描类工具的上限更严格，且不影响其他工具，并返回空。"""
        budget = ToolBudget(max_calls=100, max_scan_calls=1)
        budget.consume("scan_game_value")
        with self.assertRaises(ToolError) as context:
            budget.consume("refine_scan")
        self.assertIs(context.exception.status, ToolStatus.BUDGET_EXCEEDED)
        budget.consume("list_modifiers")

    def test_repeated_failure_with_same_input_pauses(self) -> None:
        """检查相同输入连续失败达到上限后暂停，并返回空。"""
        budget = ToolBudget(repeat_failure_limit=2)
        for _ in range(2):
            budget.consume("scan_game_value", "same")
            budget.settle("scan_game_value", "same", False)
        with self.assertRaises(ToolError) as context:
            budget.consume("scan_game_value", "same")
        self.assertIs(context.exception.status, ToolStatus.BUDGET_EXCEEDED)
        self.assertIn("改变游戏内数值", context.exception.next_step)

    def test_different_input_is_not_blocked(self) -> None:
        """检查换一个输入不会触发重复失败拦截，并返回空。"""
        budget = ToolBudget(repeat_failure_limit=1)
        budget.consume("scan_game_value", "first")
        budget.settle("scan_game_value", "first", False)
        budget.consume("scan_game_value", "second")

    def test_success_clears_failure_counter(self) -> None:
        """检查一次成功会清空该输入的失败计数，并返回空。"""
        budget = ToolBudget(repeat_failure_limit=1)
        budget.settle("scan_game_value", "sig", False)
        budget.settle("scan_game_value", "sig", True)
        budget.consume("scan_game_value", "sig")

    def test_begin_task_resets_counters(self) -> None:
        """检查开始新任务后计数归零，并返回空。"""
        budget = ToolBudget(max_calls=1)
        budget.consume("list_modifiers")
        budget.begin_task()
        budget.consume("list_modifiers")


if __name__ == "__main__":
    unittest.main()
