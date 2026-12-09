"""持久异步事件循环的跨轮复用测试。"""

import asyncio
import unittest
from concurrent.futures import CancelledError

from universal_modifier.ui.desktop.async_runtime import AsyncTaskRunner


class AsyncTaskRunnerTest(unittest.TestCase):
    """验证多个协程使用同一条事件循环。"""

    def test_reuses_same_loop_across_tasks(self) -> None:
        """检查两次任务返回同一循环标识，并返回空。"""
        runner = AsyncTaskRunner()

        async def current_loop_id() -> int:
            """等待一次调度并返回当前循环标识。"""
            await asyncio.sleep(0)
            return id(asyncio.get_running_loop())

        try:
            first = runner.run(current_loop_id(), timeout=5)
            second = runner.run(current_loop_id(), timeout=5)
        finally:
            runner.shutdown()
        self.assertEqual(first, second)

    def test_shutdown_stops_runner(self) -> None:
        """检查关闭后拒绝新任务，并返回空。"""
        runner = AsyncTaskRunner()

        async def noop() -> None:
            """执行空协程并返回空。"""
            return None

        runner.shutdown()
        with self.assertRaises(RuntimeError):
            runner.run(noop(), timeout=1)

    def test_submitted_task_can_be_cancelled(self) -> None:
        """检查提交句柄可以被取消，取消后取结果会抛出取消异常。"""
        runner = AsyncTaskRunner()

        async def slow() -> str:
            """长时间等待，给取消留出时间。"""
            await asyncio.sleep(30)
            return "完成"

        try:
            future = runner.submit(slow())
            self.assertTrue(future.cancel())
            with self.assertRaises(CancelledError):
                future.result(timeout=5)
        finally:
            runner.shutdown()


if __name__ == "__main__":
    unittest.main()
