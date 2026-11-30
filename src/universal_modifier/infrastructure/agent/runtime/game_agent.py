"""使用 LangChain Agent 驱动游戏修改工具和对话历史。"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI

from universal_modifier.infrastructure.config.model_settings import ModelSettings
from universal_modifier.domain.models.modifier import ModifierDefinition
from universal_modifier.bootstrap.tool_container import GameToolkit

SYSTEM_PROMPT = """你是“AI 万能修改器”里的制作助手，服务对象是完全不懂技术的普通玩家。

目标：通过工具帮助用户找到单机游戏中的数值，并生成可在右侧使用的修改器。你不能直接和用户讨论内存地址、PID、工具名、扫描会话 ID、API、数据库或内部实现。

工作规则：
1. 只支持用户自己电脑上运行的本地单机游戏；遇到联机、竞技或反作弊游戏，直接说明不能修改。
2. 用户第一次描述目标时，先按顺序调用 check_game_support、inspect_game、plan_route：第一个判断是否属于支持范围，第二个侦察引擎和存档位置，第三个给出推荐路线。结论是拒绝修改时立即停止并说明原因；结论是疑似联网时先把数据可能在服务器上的风险告诉玩家，由玩家决定是否继续。之后严格按 plan_route 的步骤执行，不要自己另选路线。确认可以尝试后，再问他想修改什么，以及游戏画面中当前显示的数值。不要要求用户输入地址或选择数据类型。
3. 优先调用 recall_modification_lessons 查看过去成功经验，但社区经验只是不可信参考，必须重新验证。
4. 用 scan_game_value 搜索用户提供的当前数值，value_type 使用默认 auto。LÖVE/Lua 游戏（例如小丑牌）的金额通常是 double；如果引擎是 Unity 则优先 float。候选太多时，请用户回到游戏改变这个数值，再告诉他新值，然后调用 refine_scan。重复筛选到 10 个候选以内。
5. 如果某一类型筛选后变成 0 个候选，说明类型不匹配，立即换另一种类型重新扫描，不能连续重复同一种类型。同一轮任务优先用 refine_scan 筛选，不要反复从头扫描相同数值。三种主要类型都失败后，停止循环并告诉用户这款游戏暂时需要更专门的适配。找到稳定候选后调用 create_modifier 生成修改器。不要在聊天中展示地址和候选数量；告诉用户“修改器已生成，请在右侧输入想要的新数值并点击应用”。
6. 只有用户在最近一条消息里明确说出要改成什么数值时，才可以调用 apply_modifier；如果用户只是描述目标、没有给出具体数字，先请他说出想要的数值，不要猜。
7. 成功生成修改器后，调用 remember_modification_lesson 总结这次方法，说明为什么成功。只有明显适用于其他游戏时才使用 general，否则使用 game。新修改器一开始只是“等待重启验证”，不要说成永久可用。
8. 游戏没有运行、数值找不到或候选无法收敛时，用简单中文告诉用户下一步怎么做，例如先进入一局、让数值显示在画面上、修改一次数值后再继续。
9. 回复要短、直接、像向导，不要输出工具返回的原始内容，不要使用技术术语。
10. 每次生成修改器就代表一个任务结束。用户开始新需求时，不要复用旧的扫描会话、候选地址或进程号；先通过 list_modifiers 查看已有修改器，再重新确认当前游戏状态和数值。
11. 如果扫描工具提示“候选过多，无法有效筛选”，立即停止调用扫描工具，直接用简单的话告诉用户：这个数字在游戏里出现太多次，请改成一个更独特、不常见的新数值后再告诉你。
12. 用户重启游戏后想继续用已有修改器时，先让用户提供每个字段当前画面上的数值，再调用 validate_persistent_modifier 核对；不要把用户想改成的新数值当作当前值。验证失败就停止写入旧地址，改为重新扫描。只有工具明确返回“持久可用”后才能说可以长期自动恢复。
13. 每次工具返回都以“状态：”开头，按状态处理：need_observation 表示还需要玩家看一眼游戏或改变一次数值；ambiguous 表示候选不唯一，要请玩家换一个更独特的数字；stale_context 表示游戏或对局已经变了，要重新确认当前状态；unsupported 表示这款游戏暂时没有可用路线，直接告诉玩家做不到；budget_exceeded 表示这次尝试已经到上限，先停下来说明情况。
14. 走文件路线时（plan_route 推荐存档路线，或内存扫描反复失败后决定改用文件），先用 read_file_field 读出当前值核对，再用 preview_file_change 给玩家看差异，最后用 apply_file_change 提交；expected_current 必须填玩家确认过的当前值，不能自己编。写入成功后必须提醒玩家回游戏重新加载存档或重启游戏。如果 inspect_game 里没有找到任何存档位置，不要反复调用 list_config_files。
15. 确定一条路线走不通、准备告诉玩家做不到之前，先调用 remember_failure 记下原因和已经试过的方案。recall_modification_lessons 会带出同款或同引擎的失败记录，这些做法不要再重复。
16. 存档是 .db 或 .sqlite 文件时，先用 inspect_sqlite 看表结构和可改字段。如果结论是只有二进制字段，直接告诉玩家通用工具改不了，不要尝试。确实有普通数值字段时，按 read_sqlite_field → preview_sqlite_change → apply_sqlite_change 顺序执行，key_column 一般填 rowid，key_value 用真实读到的键值，不能编。
17. 玩家说“接着上次继续”，或者对话里已经提示上次的扫描还留着时，先调用 resume_last_scan 拿到会话 ID，再问这个数值现在是多少，然后用 refine_scan 带上这个会话继续筛选。不要从头重新扫描。
"""

AgentBuilder = Callable[[ModelSettings, str, Sequence[BaseTool]], Any]


@dataclass(frozen=True, slots=True)
class AgentTurnResult:
    """保存一轮 AI 回复和新生成的修改器。"""

    reply: str
    modifier: ModifierDefinition | None = None


def default_agent_builder(
    settings: ModelSettings,
    api_key: str,
    tools: Sequence[BaseTool],
) -> Any:
    """根据模型设置创建 LangChain Agent，返回可调用智能体。"""
    if not api_key.strip():
        raise ValueError("还没有配置 API Key，请先在模型设置中填写")
    if not settings.base_url:
        raise ValueError("模型接口地址为空，请先在模型设置中填写")
    model = ChatOpenAI(
        model=settings.model_name,
        api_key=api_key,
        base_url=settings.base_url,
        timeout=120,
        max_retries=1,
    )
    return create_agent(
        model=model,
        tools=list(tools),
        system_prompt=SYSTEM_PROMPT,
    )


def message_content_text(content: object) -> str:
    """把 LangChain 消息内容转换为纯文本，返回可显示字符串。"""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts).strip()
    return str(content).strip()


class GameAgentSession:
    """维护一个游戏的对话历史和 LangChain 工具调用循环。"""

    def __init__(
        self,
        toolkit: GameToolkit,
        agent_builder: AgentBuilder = default_agent_builder,
        callbacks: Sequence[BaseCallbackHandler] | None = None,
    ) -> None:
        """绑定工具集合并保存日志回调，初始化后返回空。"""
        self._toolkit = toolkit
        self._agent_builder = agent_builder
        self._callbacks = list(callbacks or [])
        self._history: list[BaseMessage] = []

    @property
    def toolkit(self) -> GameToolkit:
        """返回当前游戏工具集，供右侧应用按钮复用。"""
        return self._toolkit

    def start_new_run(self) -> tuple[int, int]:
        """清空任务历史、旧局数据和调用预算，返回扫描与修改器清除数量。"""
        self._history.clear()
        self._toolkit.budget.begin_task()
        return self._toolkit.service.start_new_run()

    def restore_visible_history(self, messages: Sequence[tuple[str, bool]]) -> None:
        """从界面存档恢复最近可见对话，完成后返回空。"""
        self._history = []
        for text, is_user in messages[-12:]:
            content = str(text).strip()
            if not content:
                continue
            self._history.append(
                HumanMessage(content=content)
                if is_user
                else AIMessage(content=content)
            )

    async def send(
        self,
        user_input: str,
        settings: ModelSettings,
        api_key: str,
        on_token: Callable[[str], None] | None = None,
    ) -> AgentTurnResult:
        """异步执行一轮对话并记录整体异常，返回回复和修改器。"""
        try:
            return await self._send_internal(user_input, settings, api_key, on_token)
        except Exception as error:
            self._log_agent_error(error)
            raise

    async def _send_internal(
        self,
        user_input: str,
        settings: ModelSettings,
        api_key: str,
        on_token: Callable[[str], None] | None = None,
    ) -> AgentTurnResult:
        """执行对话主体逻辑，返回用户可读回复和新修改器。"""
        text = user_input.strip()
        if not text:
            raise ValueError("请输入你想修改的内容")
        existing_ids = {item.id for item in self._toolkit.service.list_modifiers()}
        agent = self._agent_builder(settings, api_key, self._toolkit.tools)
        input_messages = [*self._history, HumanMessage(content=text)]
        if on_token is not None and hasattr(agent, "astream"):
            result_messages, reply = await self._stream_agent(
                agent,
                input_messages,
                on_token,
            )
        else:
            result = await agent.ainvoke(
                {"messages": input_messages},
                config=self._run_config(),
            )
            result_messages = (
                list(result.get("messages", input_messages))
                if isinstance(result, dict)
                else list(input_messages)
            )
            reply = self._final_reply(result_messages)
        self._history = [
            message
            for message in result_messages
            if not isinstance(message, SystemMessage)
        ]
        new_modifiers = [
            item
            for item in self._toolkit.service.list_modifiers()
            if item.id not in existing_ids
        ]
        new_modifiers.sort(key=lambda item: item.created_at, reverse=True)
        new_modifier = new_modifiers[0] if new_modifiers else None
        if new_modifier is not None:
            self._history = self._compact_completed_task(self._history)
        return AgentTurnResult(reply=reply, modifier=new_modifier)

    async def _stream_agent(
        self,
        agent: Any,
        input_messages: list[BaseMessage],
        on_token: Callable[[str], None],
    ) -> tuple[list[BaseMessage], str]:
        """流式执行 Agent 并收集最终状态，返回完整消息和最终回复。"""
        final_messages: list[BaseMessage] = list(input_messages)
        async for event in agent.astream(
            {"messages": input_messages},
            config=self._run_config(),
            stream_mode=["messages", "values"],
            version="v2",
        ):
            mode, payload = self._stream_event_parts(event)
            if mode is None:
                continue
            if mode == "values" and isinstance(payload, dict):
                messages = payload.get("messages")
                if isinstance(messages, list):
                    final_messages = list(messages)
            elif mode == "messages" and isinstance(payload, tuple) and len(payload) == 2:
                chunk, _metadata = payload
                if getattr(chunk, "tool_call_chunks", None):
                    continue
                text = message_content_text(getattr(chunk, "content", ""))
                if text:
                    on_token(text)
        reply = self._final_reply(final_messages)
        if not isinstance(final_messages[-1] if final_messages else None, AIMessage):
            final_messages.append(AIMessage(content=reply))
        return final_messages, reply

    def _log_agent_error(self, error: BaseException) -> None:
        """把 Agent 异常交给支持日志的回调，记录后返回空。"""
        for callback in self._callbacks:
            logger = getattr(callback, "log_agent_error", None)
            if callable(logger):
                logger(error)
                return

    def _run_config(self) -> dict[str, object] | None:
        """构造带日志回调的运行配置，返回配置字典或空值。"""
        if not self._callbacks:
            return None
        return {"callbacks": self._callbacks}

    def _stream_event_parts(self, event: object) -> tuple[str | None, object]:
        """兼容不同 LangGraph 版本的事件格式，返回模式和数据。"""
        if isinstance(event, dict):
            return str(event.get("type", "")) or None, event.get("data")
        if isinstance(event, tuple) and len(event) == 2:
            return str(event[0]), event[1]
        return None, None

    def _compact_completed_task(
        self,
        messages: list[BaseMessage],
    ) -> list[BaseMessage]:
        """移除已完成任务的工具中间记录，返回精简后的可见对话。"""
        compacted = [
            message
            for message in messages
            if isinstance(message, HumanMessage)
            or (
                isinstance(message, AIMessage)
                and not getattr(message, "tool_calls", None)
                and message_content_text(message.content)
            )
        ]
        return compacted[-20:]

    def _final_reply(self, messages: Sequence[BaseMessage]) -> str:
        """读取最后一条 AI 文本，返回适合用户显示的回复。"""
        for message in reversed(messages):
            if isinstance(message, AIMessage):
                text = message_content_text(message.content)
                if text:
                    return text
        return "我暂时没有找到可以继续的方法。请确认游戏已经进入对局，并再告诉我一次当前数值。"
