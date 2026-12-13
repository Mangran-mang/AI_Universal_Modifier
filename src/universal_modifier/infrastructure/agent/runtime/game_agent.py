"""使用 LangChain Agent 驱动游戏修改工具和对话历史。"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI

from universal_modifier.infrastructure.config.model_settings import (
    CONTEXT_MESSAGE_HARD_LIMIT,
    ModelSettings,
)
from universal_modifier.application.services.modification_mode import modification_mode
from universal_modifier.domain.models.modifier import ModifierDefinition, PersistenceStatus
from universal_modifier.domain.models.session_archive import MAX_CONTEXT_MESSAGE_CHARS
from universal_modifier.domain.models.tool_outcome import ToolStatus
from universal_modifier.domain.models.task_state import (
    MAX_QUESTION_CHARS,
    MAX_TRACE_ENTRIES,
    MAX_TRACE_SUMMARY_CHARS,
    TaskState,
    ToolTraceEntry,
    TurnContext,
)
from universal_modifier.domain.ports.task_state import TaskStateStore
from universal_modifier.bootstrap.tool_container import GameToolkit
from universal_modifier.infrastructure.agent.runtime.turn_metrics import TurnMeter, TurnMetrics

# 各家模型把推理内容放在不同字段里，统一在这里识别。
REASONING_KEYS = ("reasoning_content", "reasoning", "thinking")
# 工具统一返回「状态：xxx」「摘要：xxx」两行，轨迹只保留这两行。
TOOL_STATUS_PREFIX = "状态："
TOOL_SUMMARY_PREFIX = "摘要："
SENTENCE_PATTERN = re.compile(r"(?<=[。！？!?\n])")



def _continues_goal(text: str) -> bool:
    return text in ("继续", "接着上次继续") or bool(
        re.fullmatch(r"(?:(?:现在|当前|剩下|还剩)(?:是|为|有)?\s*)?[+-]?\d+(?:\.\d+)?[。！]?", text)
    )


def _is_reasoning_chunk(chunk: Any) -> bool:
    """判断一个流式片段是否是模型推理内容，返回布尔值。

    推理过程只服务模型自己，玩家看到会一头雾水，因此一律丢弃。
    只有推理、没有正文的片段也应该被跳过。
    """
    extra = getattr(chunk, "additional_kwargs", None)
    if isinstance(extra, dict):
        for key in REASONING_KEYS:
            value = extra.get(key)
            if value:
                return True
    metadata = getattr(chunk, "response_metadata", None)
    if isinstance(metadata, dict):
        for key in REASONING_KEYS:
            if metadata.get(key):
                return True
    return False


SYSTEM_PROMPT = """你是“AI 万能修改器”里的制作助手，服务对象是完全不懂技术的普通玩家。

目标：通过工具帮助用户找到单机游戏中的数值，并生成可在右侧使用的修改器。你不能直接和用户讨论内存地址、PID、工具名、扫描会话 ID、API、数据库或内部实现。

工作规则：
1. 按本机支持检测处理玩家选择的本地单人玩法。游戏含有可选联网功能时，按已指定的单人模式继续。支持检测明确拒绝时停止。
2. 新任务先调用 inspect_game、plan_route。plan_route 返回的是可选清单而不是命令：可以任选一条、组合多条，清单外有更合适的做法也可以直接试。只有支持检测明确拒绝（反作弊）时才停止。直接使用玩家已给出的目标和画面数值，只补问当前步骤缺的信息。不要询问是网游还是单机、是否断网或是否坚持继续。云服务组件、一次写入无效、存档没有明文字段，都不能证明余额归属服务器。旧对话里的这种推断不要沿用。系统提示末尾可能还带着程序记录的会话进度（做到哪一步、上次扫描还剩多少候选、上一轮每个工具返回什么状态），那是客观记录，直接接着做；但上面的数值不能当成本轮的实际值，玩家已经回答过的问题不要再问一遍。
3. 系统提示末尾可能带出了与本轮目标直接相关的经验或失败记录，也可能什么都没有——程序只在明确命中时才带出。带出了就先按它判断；没带出、需要更多细节、或想看已启用的社区经验包时，调用 recall_modification_lessons 按目标检索，这是主要的检索通道，不要因为没看到自动记录就当作没有历史。优先采用匹配游戏、版本和生效时机的实测经验。向玩家说明适用条件和已有验证，区分历史记录与本次操作。失败记录只适用于当时试过的路线。通用经验提供验证方法；社区经验只作参考。
4. **扫描前先判断这个数值是什么类型，再动手**，不要一上来就用 auto 盲试：
   - 先看已有信息：游戏引擎惯例（Godot 的 int 是 64 位、Unity 的数值多为 float 或 int32、LÖVE/Lua 多为 double）、你对该游戏或同类游戏的已知事实、recall_modification_lessons 里同款游戏的记录；
   - 拿不准时先调用 search_game_info 查这个游戏的公开资料（wiki、社区帖、别人写的修改器说明），重点找"货币/资源是什么类型""存档在哪""有没有已知改法"。查到线索就按线索定类型，但必须在游戏里用实际数值验证，网上的话只能当参考；查不到或没网，就按引擎惯例先试；
   - 有把握就直接在 value_type 里指定该类型，并告诉玩家你按什么判断的；
   - 没把握时说明只能先按引擎首选类型试，失败再换；
   - 判断依据要讲给玩家听（例如"这游戏是 Godot，整数一般 64 位"），不要输出技术术语堆砌。
   然后用 scan_game_value 搜索玩家提供的当前数值。若有多个候选，请玩家回游戏自然改变一次数值，再用 refine_scan 筛选，直到唯一候选。**筛选用的一定是刚才那个会话，不要在没 refine 的情况下另开新扫描**；refine 归零时工具会自动换数据类型重试，返回的"目标类型"可能已经变了，这是正常的。若换完所有类型仍归零，说明这个数值不是单一字段（可能是界面聚合值），或者对象已经被重建——这时不要再重复扫描，改问玩家能否在同一个界面里小幅增减，或直接考虑存档、资源、模组路线。
5. 当前类型收敛到零候选时，核对数值和对局，再考虑更换数据类型。重复失败时检查是否还有本地存档路线。唯一候选可用 create_modifier 生成试用项，引导玩家在右侧试用。不要在聊天中展示地址或候选数量。
6. 只有用户在最近一条消息里明确说出要改成什么数值时，才可以调用 apply_modifier；如果用户只是描述目标、没有给出具体数字，先请他说出想要的数值，不要猜。
7. 写入读回后，请玩家在游戏里实际购买、消耗或使用一次，并在右侧确认效果。无效果时换路线或重新定位。只有玩家确认实际生效才可记录成功经验。持久定位仍需通过重启验证。
8. 游戏没有运行、数值找不到或候选无法收敛时，用简单中文告诉用户下一步怎么做，例如先进入一局、让数值显示在画面上、修改一次数值后再继续。
9. 回复要短、直接、像向导，不要输出工具返回的原始内容，不要使用技术术语。
10. 玩家开始新需求时，先通过 list_modifiers 查看已有修改器，再确认当前游戏状态和数值。禁止复用上一项任务的候选。
11. 如果扫描工具提示“候选过多，无法有效筛选”，立即停止调用扫描工具，用简单的话请玩家照常玩一下、让这个数值自然变化，然后告诉他变化后是多少。绝对不要要求玩家把数值改成某个指定数字，玩家通常无法精确控制；也不要评价数值“够不够独特”。
12. 用户重启游戏后想继续用已有修改器时，先让用户提供每个字段当前画面上的数值，再调用 validate_persistent_modifier 核对；不要把用户想改成的新数值当作当前值。验证失败就停止写入旧地址，改为重新扫描。只有工具明确返回“持久可用”后才能说可以长期自动恢复。
13. 每次工具返回都以“状态：”开头，按状态处理：need_observation 表示还需要玩家看一眼游戏或改变一次数值；ambiguous 表示候选不唯一，要请玩家照常改变一次数值再报出新数字；stale_context 表示游戏或对局已经变了，要重新确认当前状态；unsupported 表示这款游戏暂时没有可用路线，直接告诉玩家做不到；budget_exceeded 表示这次尝试已经到上限，先停下来说明情况。
14. 走 JSON 或 INI 存档路线时，用 find_file_fields 按当前画面数值寻找字段。请玩家自然改变一次并保存，检查同一个字段是否也变化，再用 read_file_field 核对、preview_file_change 预览、apply_file_change 提交。expected_current 必须用玩家确认过的数值。写入后请玩家重新加载并检查实际效果。找不到对应字段时可重新评估其他现有路线。
15. 确定一条路线走不通、准备告诉玩家做不到之前，先调用 remember_failure 记下原因和已经试过的方案。recall_modification_lessons 会带出同款或同引擎的失败记录，这些做法不要再重复。
15.1 内存里反复只找到"跟着变但写入无效"的副本时，说明数值的权威来源不在普通内存字段。这时优先考虑资源包里的脚本或数据表、游戏官方模组接口，而不是继续重扫。需要看清游戏内部结构时调用 list_analysis_tools 查看可用的分析工具。
15.2 路线可以自由选择，但这几条底线不放松：写入前必须有玩家确认过的当前值；改文件或资源前先让玩家退出游戏并备份原文件；只改侦察到的存档目录或游戏目录内的文件；不碰反作弊、不尝试绕过、不探测或修改服务器数据。
15.3 走资源路线时：先用 inspect_asset_container 和 read_asset_text 找到承载数值的脚本或数据表，从中挑一段只出现一次的原文，再用 apply_asset_rule 替换。前提是玩家已保存并退出游戏。改完让玩家启动游戏、新开一局用真实玩法验证；玩家想撤销或游戏异常时用 restore_asset_rule 还原。改的如果是“开局值”或静态规则，要明确告诉玩家它不影响当前对局余额。
15.4 游戏带官方模组接口时，按官方文档写模组文件，用 install_game_mod 装进模组目录，并告诉玩家在游戏里选择模组模式。只卸载本工具装的模组，不碰别人的。很多游戏的模组目录不在安装目录里（例如放在 AppData 的用户数据下），这时按 inspect_game 报告的位置传 location，不要假设一定在安装目录。
15.5 玩家要的效果是"每一局都能用"时，不要用内存路线承诺：内存地址每局都会变。优先考虑官方模组（每局加载时生效）或存档路线，并把生效时机说清楚。
15.5.1 肉鸽（Roguelike / Roguelite）游戏先区分每局重置的局内货币和跨局保留的成长货币。不确定时先问重开后余额是否保留。玩家想长期修改每局重置的余额时，先提醒它通常只在本局有效，建议考虑道具基础价格、角色基础属性或开局资源等固定规则，解释生效时机，等玩家选定目标。不要自行换目标、承诺一定能改或反复尝试持久化本局余额。明确只改本局时尊重原目标。
15.6 界面会注明本次意图。做成持久修改器时，禁止退回单次修改或引导使用临时条目。仅定位到当前值不算完成。no_persistent_rule 表示这项无法复用，继续检查同一目标的其他规则、存档、资源或官方模组，说明实际生效范围。只改一次时禁止持久写入。持久改动由程序弹窗逐项确认，玩家拒绝后立即停止本轮，不要再次申请。
16. 存档是 .db 或 .sqlite 文件时，先用 inspect_sqlite 看表结构和可改字段。如果结论是只有二进制字段，直接告诉玩家通用工具改不了，不要尝试。确实有普通数值字段时，按 read_sqlite_field → preview_sqlite_change → apply_sqlite_change 顺序执行，key_column 一般填 rowid，key_value 用真实读到的键值，不能编。
17. 玩家说“接着上次继续”、对话提示上次的扫描还留着，或你上一轮让玩家改变数值而他已提供新值时，调用 resume_last_scan 获取当前有效的扫描会话。已有新值就用它继续筛选，否则先询问新值。只有确认没有可继续的扫描时才考虑新扫描。
18. 玩家只能“照常玩，然后告诉我现在是多少”。任何情况下都不要要求玩家把游戏里的数值调整成某个特定数字，也不要一次问多个数值。每轮只需要一个信息：现在显示的是多少。
19. 只有玩家明确说「以后都这样」「每次都这样」「记住」这类跨会话要求时，才调用 remember_user_preference 记录。一次性要求不要记录，也不要替玩家总结他没说过的偏好。
"""

AgentBuilder = Callable[[ModelSettings, str, Sequence[BaseTool], str], Any]


@dataclass(frozen=True, slots=True)
class AgentTurnResult:
    """保存一轮 AI 回复和新生成的修改器。"""

    reply: str
    modifier: ModifierDefinition | None = None
    metrics: TurnMetrics | None = None


def chat_model_options(settings: ModelSettings, api_key: str) -> dict[str, Any]:
    """把用户设置转成 ChatOpenAI 参数，返回关键字字典。

    思考开关和强度只有 DeepSeek 认识，其他 OpenAI 兼容服务收到未知字段会报错，
    所以只对 DeepSeek 预设下发；自定义模型保持完全由用户控制。
    """
    options: dict[str, Any] = {
        "model": settings.model_name,
        "api_key": api_key,
        "base_url": settings.base_url,
        "timeout": 120,
        "max_retries": 1,
    }
    if settings.max_output_tokens > 0:
        options["max_tokens"] = settings.max_output_tokens
    if settings.preset_id.startswith("deepseek"):
        if settings.base_url.rstrip("/") == "https://api.deepseek.com":
            options["stream_usage"] = True
        extra_body: dict[str, Any] = {
            "thinking": {"type": "enabled" if settings.thinking_enabled else "disabled"}
        }
        if settings.thinking_enabled:
            extra_body["reasoning_effort"] = settings.reasoning_effort
        options["extra_body"] = extra_body
    return options


def default_agent_builder(
    settings: ModelSettings,
    api_key: str,
    tools: Sequence[BaseTool],
    extra_context: str = "",
) -> Any:
    """根据模型设置创建 LangChain Agent，返回可调用智能体。

    extra_context 是每轮自动带出的历史记录和用户偏好，为空时只使用固定系统提示。
    """
    if not api_key.strip():
        raise ValueError("还没有配置 API Key，请先在模型设置中填写")
    if not settings.base_url:
        raise ValueError("模型接口地址为空，请先在模型设置中填写")
    model = ChatOpenAI(**chat_model_options(settings, api_key))
    system_prompt = SYSTEM_PROMPT
    if extra_context.strip():
        system_prompt = f"{SYSTEM_PROMPT}\n\n{extra_context.strip()}"
    return create_agent(
        model=model,
        tools=list(tools),
        system_prompt=system_prompt,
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


def split_tool_status(text: str) -> tuple[str, str]:
    """从工具返回文本里取出状态码和摘要，返回二元组。

    工具统一返回「状态：xxx（说明）」「摘要：xxx」两行；没有这两种行时
    退化成第一行文本，保证轨迹里始终有一句可读的结论。
    """
    status = ""
    summary = ""
    fallback = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if not fallback:
            fallback = line
        if not status and line.startswith(TOOL_STATUS_PREFIX):
            status = line[len(TOOL_STATUS_PREFIX) :].split("（")[0].strip()
        elif not summary and line.startswith(TOOL_SUMMARY_PREFIX):
            summary = line[len(TOOL_SUMMARY_PREFIX) :].strip()
    if not summary:
        summary = fallback
    return status[:40], summary[:MAX_TRACE_SUMMARY_CHARS]


def tool_trace_from_messages(messages: Sequence[BaseMessage]) -> tuple[ToolTraceEntry, ...]:
    """把本轮的 ToolMessage 压缩成可注入下一轮的轨迹条目，返回元组。"""
    entries: list[ToolTraceEntry] = []
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        status, summary = split_tool_status(message_content_text(message.content))
        name = str(getattr(message, "name", "") or "未知工具")
        entries.append(ToolTraceEntry(tool=name[:60], status=status, summary=summary))
    return tuple(entries[-MAX_TRACE_ENTRIES:])


def open_question_from_reply(reply: str) -> str:
    """取回复里最后一个问句，作为留给玩家待确认的问题，返回文本。"""
    for sentence in reversed(SENTENCE_PATTERN.split(reply.strip())):
        text = sentence.strip()
        if text.endswith(("？", "?")):
            return text[:MAX_QUESTION_CHARS]
    return ""


class GameAgentSession:
    """维护一个游戏的对话历史和 LangChain 工具调用循环。"""

    def __init__(
        self,
        toolkit: GameToolkit,
        agent_builder: AgentBuilder = default_agent_builder,
        callbacks: Sequence[BaseCallbackHandler] | None = None,
        task_state_store: TaskStateStore | None = None,
    ) -> None:
        """绑定工具集合、日志回调和任务状态存储，初始化后返回空。"""
        self._toolkit = toolkit
        self._agent_builder = agent_builder
        self._callbacks = list(callbacks or [])
        self._history: list[BaseMessage] = []
        self._task_state_store = task_state_store
        self._task_state: TaskState | None = None

    @property
    def toolkit(self) -> GameToolkit:
        """返回当前游戏工具集，供右侧应用按钮复用。"""
        return self._toolkit

    @property
    def task_state(self) -> TaskState:
        """返回当前任务进度，首次访问时从磁盘恢复，返回状态对象。"""
        if self._task_state is None:
            self._task_state = self._load_task_state()
        return self._task_state

    def reset_dialogue(self) -> None:
        """清除用户原话、追问与工具轨迹，保留实际操作进度。"""
        self._history.clear()
        self._task_state = replace(
            self.task_state, goal="", subject="", target_value="", last_observation="", open_question="", tool_trace=(),
        )
        self._save_task_state()

    def start_new_goal(self) -> None:
        """更换目标，清理扫描和对话，保留本局已经生成的修改器。"""
        self._toolkit.service.start_new_goal()
        self._history.clear()
        self._toolkit.budget.begin_task()
        self._reset_task_state()

    def note_effect(self, result: str) -> None:
        self._task_state = replace(self.task_state, effect=result, open_question="", interrupted=False)
        self._save_task_state()

    def start_new_run(self) -> tuple[int, int]:
        """清空任务历史、旧局数据和调用预算，返回扫描与修改器清除数量。"""
        counts = self._toolkit.service.start_new_run()
        self._history.clear()
        self._toolkit.budget.begin_task()
        self._reset_task_state()
        return counts

    def restore_visible_history(self, messages: Sequence[tuple[str, bool]]) -> None:
        """从界面存档恢复最近可见对话，完成后返回空。

        这里按硬上限恢复，实际带多少条由本轮模型设置决定。
        """
        self._history = []
        for text, is_user in messages[-CONTEXT_MESSAGE_HARD_LIMIT:]:
            content = text.strip()[:MAX_CONTEXT_MESSAGE_CHARS]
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
        *,
        turn_context: TurnContext = TurnContext(),
        activity_callback: BaseCallbackHandler | None = None,
    ) -> AgentTurnResult:
        """异步执行一轮对话并记录整体异常，返回回复和修改器。"""
        try:
            if not turn_context.intent:
                turn_context = replace(turn_context, intent=self.task_state.intent)
            with modification_mode(turn_context.intent):
                return await self._send_internal(
                    user_input, settings, api_key, on_token, turn_context, activity_callback
                )
        except Exception as error:
            self._log_agent_error(error)
            raise

    async def _send_internal(
        self,
        user_input: str,
        settings: ModelSettings,
        api_key: str,
        on_token: Callable[[str], None] | None = None,
        turn_context: TurnContext = TurnContext(),
        activity_callback: BaseCallbackHandler | None = None,
    ) -> AgentTurnResult:
        """执行对话主体逻辑，返回用户可读回复和新修改器。"""
        text = user_input.strip()
        if not text:
            raise ValueError("请输入你想修改的内容")
        meter = TurnMeter()
        callbacks = [*self._callbacks, meter]
        if activity_callback is not None:
            callbacks.append(activity_callback)
        config = {"callbacks": callbacks}
        existing = {item.id: item for item in self._toolkit.service.list_modifiers()}
        # 每轮带入的历史条数由用户在模型设置里决定，避免长对话把工具结果挤出窗口。
        limit = max(2, min(settings.context_messages, CONTEXT_MESSAGE_HARD_LIMIT))
        state = self.task_state
        current = state.with_input(text, turn_context)
        self._task_state = current
        if state.subject and current.subject != state.subject:
            state = replace(state, last_observation="", open_question="", effect="", tool_trace=())
        # 预算是「一轮工具调用」的闸门，必须每轮清零；否则整个会话累计
        # 到上限后，后面每一轮都会被拒绝，表现为 AI 忽然什么都不肯做。
        self._restart_budget()
        tools = self._toolkit.tools
        extra = self._extra_context(state, text, turn_context)
        if not settings.web_search_enabled:
            tools = [tool for tool in tools if getattr(tool, "name", "") != "search_game_info"]
            if turn_context.intent:
                extra += "\n联网检索未开启，请跳过联网查询，不要请求搜索工具。"
        agent = self._agent_builder(settings, api_key, tools, extra)
        history = self._history[-limit:]
        input_messages = list(history)
        if state.goal and _continues_goal(text) and not any(
            isinstance(item, HumanMessage) and item.content == state.goal for item in history
        ):
            input_messages.append(HumanMessage(content=f"此前的任务描述（仅供回顾）：{state.goal}"))
        if turn_context.save_observation:
            input_messages.append(HumanMessage(
                content=f"本局最近一次只读存档对照（仅供参考）：{turn_context.save_observation[:500]}"
            ))
        input_messages = input_messages[-limit:]
        input_messages.append(HumanMessage(content=text))
        if on_token is not None and hasattr(agent, "astream"):
            reply, result_messages = await self._stream_agent(
                agent,
                input_messages,
                on_token,
                config,
            )
        else:
            result = await agent.ainvoke(
                {"messages": input_messages},
                config=config,
            )
            result_messages = (
                list(result.get("messages", input_messages))
                if isinstance(result, dict)
                else list(input_messages)
            )
            reply = self._final_reply(result_messages)
        saved = self._toolkit.service.list_modifiers()
        new_modifiers = [item for item in saved if item.id not in existing]
        new_modifiers.sort(key=lambda item: item.created_at, reverse=True)
        # AI 也可以直接验证旧条目。验证推进后把新状态同步到右侧徽章。
        validated = next((
            item for item in saved if item.id in existing
            and item.validation_runs > existing[item.id].validation_runs
        ), None)
        if turn_context.intent == "persistent" and new_modifiers:
            new_modifiers = [
                item for item in new_modifiers
                if item.persistence_status not in (PersistenceStatus.TEMPORARY, PersistenceStatus.EXPIRED)
            ]
            if not new_modifiers:
                reply = "本轮没有生成可跨重启复用的修改器。已保留持久模式，请继续核对其他可用方案。"
            elif new_modifiers[0].persistence_status is PersistenceStatus.CANDIDATE:
                reply += (
                    "\n\n已保存待验证规则。请先在右侧试用并确认效果，再分别重启游戏两次，"
                    "每次点击「重启后验证并恢复」核对当时的画面数值。"
                )
        elif turn_context.intent == "persistent" and not validated and any(
            entry.status == ToolStatus.NO_PERSISTENT_RULE
            for entry in tool_trace_from_messages(result_messages)
        ):
            reply += "\n\n本轮没有新增可复用的修改器，已阻止临时修改。"
        new_modifier = new_modifiers[0] if new_modifiers else validated
        self._history.extend((
            HumanMessage(content=text[:MAX_CONTEXT_MESSAGE_CHARS]),
            AIMessage(content=reply[:MAX_CONTEXT_MESSAGE_CHARS]),
        ))
        self._history = self._history[-limit:]
        self._record_turn(self.task_state, result_messages, reply)
        return AgentTurnResult(
            reply=reply, modifier=new_modifier,
            metrics=meter.snapshot(result_messages[len(input_messages):]),
        )

    async def _stream_agent(
        self,
        agent: Any,
        input_messages: list[BaseMessage],
        on_token: Callable[[str], None],
        config: dict,
    ) -> tuple[str, list[BaseMessage]]:
        """流式执行 Agent 并收集最终状态，返回回复和最终消息列表。"""
        final_messages: list[BaseMessage] = list(input_messages)
        async for event in agent.astream(
            {"messages": input_messages},
            config=config,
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
                if _is_reasoning_chunk(chunk):
                    # 推理过程只用于模型内部思考，绝不推给界面
                    continue
                text = message_content_text(getattr(chunk, "content", ""))
                if text:
                    on_token(text)
        return self._final_reply(final_messages), final_messages

    def _extra_context(self, state: TaskState, user_input: str, context: TurnContext) -> str:
        """把任务进度和检索到的历史记录拼成系统提示附录，返回文本。"""
        query = user_input
        if state.goal and _continues_goal(user_input):
            query = state.goal
        blocks = [block for block in (state.render(), self._memory_context(query), context.instructions()) if block]
        return "\n\n".join(blocks)

    def _restart_budget(self) -> None:
        """清空上一轮的工具调用计数，完成后返回空。"""
        begin = getattr(getattr(self._toolkit, "budget", None), "begin_task", None)
        if not callable(begin):
            return
        try:
            begin()
        except (ValueError, RuntimeError):
            return

    def _record_turn(
        self,
        state: TaskState,
        messages: Sequence[BaseMessage],
        reply: str,
    ) -> None:
        """把本轮工具轨迹和服务进度写回任务状态，完成后返回空。"""
        snapshot = self._progress_snapshot()
        self._task_state = state.next_turn(
            inspected=self._as_bool(snapshot.get("inspected")),
            planned=self._as_bool(snapshot.get("planned")),
            route=self._as_text(snapshot.get("route")),
            scan_summary=self._as_text(snapshot.get("scan_summary")),
            open_question=open_question_from_reply(reply),
            tried_routes=self._as_routes(snapshot.get("tried_routes")),
            tool_trace=tool_trace_from_messages(messages),
        )
        self._save_task_state()

    def note_interrupted(self) -> None:
        """记录一次没做完的轮次，让下一轮知道上次停在哪里。

        中断时拿不到最终消息列表，所以只按服务侧的客观事实刷新进度，
        保留上一轮已有的工具轨迹。
        """
        snapshot = self._progress_snapshot()
        self._task_state = self.task_state.next_turn(
            inspected=self._as_bool(snapshot.get("inspected")),
            planned=self._as_bool(snapshot.get("planned")),
            route=self._as_text(snapshot.get("route")),
            scan_summary=self._as_text(snapshot.get("scan_summary")),
            interrupted=True,
            tried_routes=self._as_routes(snapshot.get("tried_routes")),
        )
        self._save_task_state()

    def _progress_snapshot(self) -> dict[str, object]:
        """读取服务侧已经确定的进度事实，失败时返回空字典。"""
        reader = getattr(self._toolkit.service, "progress_snapshot", None)
        if not callable(reader):
            return {}
        try:
            snapshot = reader()
        except (ValueError, RuntimeError, OSError):
            return {}
        return snapshot if isinstance(snapshot, dict) else {}

    @staticmethod
    def _as_bool(value: object) -> bool | None:
        """把可选进度字段转换为布尔值，缺失时返回空值。"""
        return value if isinstance(value, bool) else None

    @staticmethod
    def _as_text(value: object) -> str | None:
        """把可选进度字段转换为文本，缺失时返回空值。"""
        return value if isinstance(value, str) else None

    @staticmethod
    def _as_routes(value: object) -> tuple[str, ...] | None:
        """把可选进度字段转换为路线元组，缺失时返回空值。"""
        if not isinstance(value, (list, tuple)):
            return None
        return tuple(str(item) for item in value if isinstance(item, str))

    def _workspace_id(self) -> str:
        """读取当前游戏工作区标识，取不到时返回空字符串。"""
        workspace = getattr(self._toolkit.service, "workspace", None)
        workspace_id = getattr(workspace, "id", "")
        return workspace_id if isinstance(workspace_id, str) else ""

    def _load_task_state(self) -> TaskState:
        """从磁盘恢复任务进度，没有记录或读取失败时返回空状态。"""
        workspace_id = self._workspace_id()
        store = self._task_state_store
        if store is None or not workspace_id:
            return TaskState(workspace_id=workspace_id)
        try:
            loaded = store.load(workspace_id)
        except (OSError, ValueError, RuntimeError):
            return TaskState(workspace_id=workspace_id)
        if loaded is None:
            return TaskState(workspace_id=workspace_id)
        # 试用标识仅在原进程有效，重启后不能让用户点击不存在的确认按钮。
        if loaded.effect == "等待玩家确认效果":
            return replace(loaded, effect="上次试用未确认，需重新试用")
        return loaded

    def _save_task_state(self) -> None:
        """把当前任务进度写回磁盘，失败时不影响本轮对话。"""
        store = self._task_state_store
        state = self._task_state
        if store is None or state is None or not state.workspace_id:
            return
        try:
            store.save(state)
        except (OSError, ValueError, RuntimeError):
            return

    def _reset_task_state(self) -> None:
        """清空任务进度并删除磁盘记录，完成后返回空。"""
        workspace_id = self._workspace_id()
        self._task_state = TaskState(workspace_id=workspace_id)
        store = self._task_state_store
        if store is None or not workspace_id:
            return
        try:
            store.clear(workspace_id)
        except (OSError, ValueError, RuntimeError):
            return

    def _memory_context(self, user_input: str) -> str:
        """读取本轮相关经验和用户偏好，返回要拼进系统提示的文本。"""
        builder = getattr(self._toolkit.service, "build_memory_context", None)
        if not callable(builder):
            return ""
        try:
            return builder(user_input)
        except (ValueError, RuntimeError, OSError):
            # 记忆读取失败不能阻断本轮对话，退化成没有历史记录。
            return ""

    def _log_agent_error(self, error: BaseException) -> None:
        """把 Agent 异常交给支持日志的回调，记录后返回空。"""
        for callback in self._callbacks:
            logger = getattr(callback, "log_agent_error", None)
            if callable(logger):
                logger(error)
                return

    def _stream_event_parts(self, event: object) -> tuple[str | None, object]:
        """兼容不同 LangGraph 版本的事件格式，返回模式和数据。"""
        if isinstance(event, dict):
            return str(event.get("type", "")) or None, event.get("data")
        if isinstance(event, tuple) and len(event) == 2:
            return str(event[0]), event[1]
        return None, None

    def _final_reply(self, messages: Sequence[BaseMessage]) -> str:
        """读取最后一条 AI 文本，返回适合用户显示的回复。"""
        for message in reversed(messages):
            if isinstance(message, HumanMessage):
                break
            if isinstance(message, AIMessage) and not message.tool_calls:
                text = message_content_text(message.content)
                if text:
                    return text
        return "我暂时没有找到可以继续的方法。请确认游戏已经进入对局，并再告诉我一次当前数值。"
