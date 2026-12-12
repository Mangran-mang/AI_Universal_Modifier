"""聊天工作线程流式缓冲的单元测试。"""

import threading
import time
from pathlib import Path
from universal_modifier.domain.models.task_state import TurnContext
from universal_modifier.application.services.write_confirmation import WritePreview
import unittest
from concurrent.futures import Future

from universal_modifier.infrastructure.agent.runtime.game_agent import AgentTurnResult
from universal_modifier.ui.desktop.workers import AgentChatWorker


def make_worker() -> AgentChatWorker:
    """构造一个只用于缓冲测试的工作线程，返回实例。"""
    return AgentChatWorker(
        session=None,
        user_input="",
        settings=None,
        api_key="",
        async_runner=None,
    )


class FakeRunner:
    """把协程换成可手动取消的 Future，用于测试取消路径。"""

    def __init__(self) -> None:
        """创建空的提交记录，初始化后返回空。"""
        self.futures: list[Future] = []

    def submit(self, coroutine) -> Future:
        """关闭协程并返回一个尚未完成的 Future。"""
        coroutine.close()
        future: Future = Future()
        self.futures.append(future)
        return future


class FakeSession:
    """提供设置停止标记后可中断的 send。"""

    async def send(self, *_args, **_kwargs) -> AgentTurnResult:
        """返回固定回复，实际不会执行。"""
        return AgentTurnResult(reply="不应走到这里")


class AgentChatWorkerBufferTest(unittest.TestCase):
    """验证流式文本不经过 Qt 信号，而是靠加锁缓冲传递。"""

    def test_collects_tokens_in_order(self) -> None:
        """检查单线程追加后能按顺序取回，并返回空。"""
        worker = make_worker()
        worker.collect_token("金币")
        worker.collect_token("正在")
        worker.collect_token("定位")
        self.assertEqual(worker.drain_tokens(), "金币正在定位")

    def test_drain_clears_buffer(self) -> None:
        """检查取走后缓冲被清空，并返回空。"""
        worker = make_worker()
        worker.collect_token("abc")
        self.assertEqual(worker.drain_tokens(), "abc")
        self.assertEqual(worker.drain_tokens(), "")

    def test_ignores_empty_text(self) -> None:
        """检查空片段不会被缓存，并返回空。"""
        worker = make_worker()
        worker.collect_token("")
        self.assertEqual(worker.drain_tokens(), "")

    def test_collects_tokens_from_many_threads(self) -> None:
        """检查多线程并发追加不会丢片段，并返回空。"""
        worker = make_worker()
        total = 0

        def produce(prefix: str) -> None:
            nonlocal total
            for index in range(250):
                worker.collect_token(f"{prefix}{index};")
                total += 1

        threads = [
            threading.Thread(target=produce, args=(prefix,))
            for prefix in ("a", "b", "c", "d")
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        text = worker.drain_tokens()
        self.assertEqual(total, 1000)
        self.assertEqual(text.count(";"), 1000)

    def test_no_signal_is_exposed(self) -> None:
        """确认工作线程不再暴露 token 信号，避免跨线程 Qt 调用。"""
        worker = make_worker()
        self.assertFalse(hasattr(worker, "token"))


class AgentChatWorkerCancelTest(unittest.TestCase):
    """验证停止请求不会把半截结果当成完成。"""

    def test_cancel_stops_pending_write_confirmation(self) -> None:
        worker = AgentChatWorker(None, "", None, "", None, turn_context=TurnContext("persistent"))
        results = []
        preview = WritePreview("demo", "test", Path("save.ini"), "100 → 200")
        thread = threading.Thread(target=lambda: results.append(worker._request_write(preview)))
        thread.start()
        self.addCleanup(worker.cancel)
        deadline = time.monotonic() + 2
        request = worker.next_write_prompt()
        while request is None and time.monotonic() < deadline:
            time.sleep(0.01)
            request = worker.next_write_prompt()
        self.assertIsNotNone(request)
        worker.cancel()
        request[1].set_result(True)
        thread.join(timeout=2)
        self.assertEqual(results, [False])
        self.assertFalse(worker._request_write(preview))

    def test_cancel_marks_turn_as_cancelled(self) -> None:
        """检查取消后发出取消信号而不是完成信号。"""
        runner = FakeRunner()
        worker = AgentChatWorker(
            session=FakeSession(),
            user_input="改金币",
            settings=None,
            api_key="",
            async_runner=runner,
        )
        events: list[str] = []
        worker.cancelled.connect(lambda: events.append("cancelled"))
        worker.completed.connect(lambda _result: events.append("completed"))

        worker.cancel()
        worker.run()

        self.assertEqual(events, ["cancelled"])
        self.assertEqual(len(runner.futures), 1)
        self.assertTrue(runner.futures[0].cancelled())

    def test_cancel_after_started_is_not_reported_as_failure(self) -> None:
        """检查已经在跑的请求被取消后不会显示成错误。"""
        runner = FakeRunner()
        worker = AgentChatWorker(
            session=FakeSession(),
            user_input="改金币",
            settings=None,
            api_key="",
            async_runner=runner,
        )
        events: list[str] = []
        worker.cancelled.connect(lambda: events.append("cancelled"))
        worker.failed.connect(lambda _message: events.append("failed"))

        worker.cancel()
        runner.futures.clear()
        worker.run()

        self.assertEqual(events, ["cancelled"])


if __name__ == "__main__":
    unittest.main()
