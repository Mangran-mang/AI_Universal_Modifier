"""在后台维护唯一异步事件循环，供模型和写入任务共用。"""

import asyncio
import threading
from collections.abc import Coroutine
from concurrent.futures import Future
from typing import Any


class AsyncTaskRunner:
    """在独立线程中运行持久事件循环，避免 HTTP 连接跨循环失效。"""

    def __init__(self, startup_timeout: float = 5.0) -> None:
        """启动异步循环线程，初始化完成后返回空。"""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="UniversalModifierAsyncLoop",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(startup_timeout):
            raise RuntimeError("异步任务循环启动超时")

    def _run_loop(self) -> None:
        """创建并持续运行事件循环，线程结束后清理任务。"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    def submit(
        self,
        coroutine: Coroutine[Any, Any, Any],
    ) -> Future[Any]:
        """把协程提交到持久循环并立即返回句柄，供调用方随时取消。"""
        loop = self._loop
        if loop is None or not self._thread.is_alive():
            coroutine.close()
            raise RuntimeError("异步任务循环未运行")
        return asyncio.run_coroutine_threadsafe(coroutine, loop)

    def run(self, coroutine: Coroutine[Any, Any, Any], timeout: float | None = None) -> Any:
        """把协程提交到持久循环并等待结果，返回协程执行结果。"""
        future = self.submit(coroutine)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
            raise

    def shutdown(self, timeout: float = 5.0) -> None:
        """停止事件循环并等待线程退出，完成后返回空。"""
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)
