"""把异步 AI 和游戏写入操作放到后台线程。"""

import asyncio
import threading
from queue import Empty, SimpleQueue

from universal_modifier.application.services.write_confirmation import WritePreview, write_confirmation
from universal_modifier.domain.models.task_state import TurnContext
from concurrent.futures import CancelledError, Future
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.infrastructure.config.model_settings import ModelSettings
from universal_modifier.infrastructure.agent.runtime.game_agent import AgentTurnResult, GameAgentSession
from universal_modifier.domain.models.modifier import ModifierScalar
from universal_modifier.domain.ports.modifier import ModifierValidationResult
from universal_modifier.ui.desktop.activity_feed import ActivityFeed
from universal_modifier.ui.desktop.async_runtime import AsyncTaskRunner
from universal_modifier.ui.desktop.backend_client import BackendSession
from universal_modifier.infrastructure.game.files.meme_mayhem_campaign import set_campaign_gold


class CampaignGoldWorker(QThread):
    """在后台生成、复核或还原普通对局的资源包。"""

    def __init__(self, game: Path, amount: int | None, parent, backend=None) -> None:
        super().__init__(parent)
        self.game = game
        self.backend = backend
        self.amount = amount
        self.message = ""

    def run(self) -> None:
        try:
            if self.backend:
                self.backend.call("campaign", None, self.game, self.amount)
            else:
                set_campaign_gold(self.game, self.amount)
        except Exception as error:
            self.message = f"资源未更新：{error}"
        else:
            self.message = (
                "已还原原版开局金币。"
                if self.amount is None
                else (
                    f"普通对局基础金币已设为 {self.amount:,}。"
                    "启动游戏并新开普通对局时按这个数发放，角色加成另计；"
                    "当前对局里的余额不受影响。"
                )
            )


def friendly_agent_error(error: Exception) -> str:
    """把模型调用异常转换为普通用户能理解的提示，返回中文文本。"""
    message = str(error).strip()
    lowered = message.casefold()
    if "401" in lowered or "authentication" in lowered or "api key" in lowered:
        return "API Key 似乎不正确，请在模型设置中重新填写。"
    if "timeout" in lowered or "timed out" in lowered:
        return "AI 响应超时了，请检查网络后重试。"
    if "connection" in lowered or "connect" in lowered:
        return "无法连接模型服务，请检查接口地址和网络。"
    if len(message) > 160:
        message = message[:160] + "……"
    return f"这次分析没有完成：{message or '未知错误'}"


def friendly_apply_error(error: Exception) -> str:
    """把游戏写入异常转换为普通用户提示，返回中文文本。"""
    message = str(error).strip()
    if "进程" in message or "游戏" in message:
        return f"修改没有完成：{message}"
    if len(message) > 160:
        message = message[:160] + "……"
    return f"修改没有完成：{message or '请确认游戏仍在运行'}"


class AgentChatWorker(QThread):
    """在后台执行一次 Agent 对话，避免阻塞界面。

    流式文本不经过 Qt 信号，而是写进加锁缓冲，由界面线程定时取走。
    这样异步线程完全不会接触任何 Qt 对象，避免跨线程调用引发的原生崩溃。
    """

    completed = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        session: GameAgentSession | BackendSession,
        user_input: str,
        settings: ModelSettings,
        api_key: str,
        async_runner: AsyncTaskRunner,
        parent=None,
        turn_context: TurnContext = TurnContext(),
    ) -> None:
        """保存本轮对话参数和共享异步循环，初始化线程后返回空。"""
        super().__init__(parent)
        self._session = session
        self._user_input = user_input
        self._settings = settings
        self._api_key = api_key
        self._async_runner = async_runner
        self.activity = ActivityFeed()
        self._token_lock = threading.Lock()
        self._token_buffer: list[str] = []
        self._stop_requested = threading.Event()
        self._future: Future | None = None
        self._turn_context = turn_context
        self._prompts: SimpleQueue[tuple[WritePreview, Future[bool]]] = SimpleQueue()
        self._prompts_closed = threading.Event()

    def _request_write(self, preview: WritePreview) -> bool:
        """工具线程等待 UI 响应，取消或退出后不接受迟到的确认。"""
        if self._prompts_closed.is_set() or self._turn_context.intent != "persistent":
            return False
        response: Future[bool] = Future()
        self._prompts.put((preview, response))
        while not self._prompts_closed.is_set():
            try:
                approved = response.result(timeout=0.1)
            except TimeoutError:
                continue
            if not approved:
                self._prompts_closed.set()
            return approved and not self._prompts_closed.is_set()
        return False

    def next_write_prompt(self) -> tuple[WritePreview, Future[bool]] | None:
        if self._prompts_closed.is_set():
            return None
        try:
            return self._prompts.get_nowait()
        except Empty:
            return None

    async def _send(self) -> AgentTurnResult:
        with write_confirmation(self._request_write):
            options = {"stop": self._stop_requested} if isinstance(self._session, BackendSession) else {}
            return await self._session.send(
                self._user_input, self._settings, self._api_key,
                on_token=self.collect_token, turn_context=self._turn_context,
                activity_callback=self.activity, **options,
            )

    def run(self) -> None:
        """在共享事件循环执行 Agent 调用并发送结果，结束后返回空。"""
        try:
            future = self._async_runner.submit(self._send())
            # 先挂上句柄再检查停止标记，避免「点停止」和「刚提交」之间漏掉取消。
            self._future = future
            if self._stop_requested.is_set() and not isinstance(self._session, BackendSession):
                future.cancel()
            result: AgentTurnResult = future.result()
        except (CancelledError, asyncio.CancelledError):
            self.cancelled.emit()
            return
        except Exception as error:
            if self._stop_requested.is_set():
                self.cancelled.emit()
                return
            self.failed.emit(friendly_agent_error(error))
            return
        finally:
            self._prompts_closed.set()
        if self._stop_requested.is_set():
            self.cancelled.emit()
            return
        self.completed.emit(result)

    def cancel(self) -> None:
        """请求中止本轮对话，完成后返回空。

        取消只保证不再把结果推给界面；已经进入工具线程的调用会自然跑完再结束。
        """
        self._prompts_closed.set()
        self._stop_requested.set()
        future = self._future
        # 跨进程取消需要等待后台回执，不能提前销毁本轮的确认和事件缓冲。
        if future is not None and not isinstance(self._session, BackendSession):
            future.cancel()

    def collect_token(self, text: str) -> None:
        """在任意线程里缓存一个流式片段，完成后返回空。"""
        if not text:
            return
        with self._token_lock:
            self._token_buffer.append(text)

    def drain_tokens(self) -> str:
        """取走并清空缓存的流式片段，返回拼接后的文本。"""
        with self._token_lock:
            if not self._token_buffer:
                return ""
            text = "".join(self._token_buffer)
            self._token_buffer.clear()
        return text


class ModifierApplyWorker(QThread):
    """在后台把右侧输入值真正写入游戏进程。"""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        service: GameToolService | BackendSession,
        modifier_id: str,
        values: dict[str, ModifierScalar],
        intent: str,
        async_runner: AsyncTaskRunner,
        quiet: bool = False,
        parent=None,
    ) -> None:
        """保存修改器、输入值和共享异步循环，初始化线程后返回空。"""
        super().__init__(parent)
        self._service = service
        self._modifier_id = modifier_id
        self._values = values
        self._intent = intent
        self._async_runner = async_runner
        self._quiet = quiet

    def run(self) -> None:
        """在共享事件循环执行内存写入并发送结果，结束后返回空。"""
        try:
            result = self._async_runner.run(
                self._service.apply_modifier(
                    self._modifier_id,
                    self._values,
                    intent=self._intent,
                    quiet=self._quiet,
                )
            )
        except Exception as error:
            self.failed.emit(friendly_apply_error(error))
            return
        self.completed.emit(result)


class ModifierValidationWorker(QThread):
    """在后台核对当前画面数值并更新持久化状态。"""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        service: GameToolService | BackendSession,
        modifier_id: str,
        current_values: dict[str, ModifierScalar],
        async_runner: AsyncTaskRunner,
        parent=None,
    ) -> None:
        """保存修改器、当前值和共享异步循环，初始化线程后返回空。"""
        super().__init__(parent)
        self._service = service
        self._modifier_id = modifier_id
        self._current_values = current_values
        self._async_runner = async_runner

    def run(self) -> None:
        """在共享事件循环验证定位并发送结果，结束后返回空。"""
        try:
            result: ModifierValidationResult = self._async_runner.run(
                self._service.validate_persistent_modifier(
                    self._modifier_id,
                    self._current_values,
                )
            )
        except Exception as error:
            self.failed.emit(friendly_apply_error(error))
            return
        self.completed.emit(result)
