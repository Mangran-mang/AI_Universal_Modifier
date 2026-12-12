"""LangChain Agent 会话历史和修改器输出测试。"""

from dataclasses import replace
from universal_modifier.domain.models.task_state import TurnContext
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings
from universal_modifier.infrastructure.agent.runtime.game_agent import (
    AgentTurnResult,
    GameAgentSession,
    chat_model_options,
    default_agent_builder,
    open_question_from_reply,
    split_tool_status,
)
from universal_modifier.infrastructure.persistence.tasks.task_state_store import (
    JsonTaskStateRepository,
)
from universal_modifier.domain.models.modifier import ModifierDefinition, ModifierField, ModifierValueType
from universal_modifier.domain.models.session_archive import MAX_CONTEXT_MESSAGES


class FakeGameService:
    """保存测试修改器列表的模拟服务。"""

    def __init__(self) -> None:
        """创建空修改器列表，初始化后返回空。"""
        self.modifiers: list[ModifierDefinition] = []

    def list_modifiers(self) -> list[ModifierDefinition]:
        """返回当前测试修改器列表。"""
        return list(self.modifiers)


class FakeAgent:
    """模拟一次工具调用后生成回复和修改器。"""

    def __init__(self, service: FakeGameService) -> None:
        """保存测试服务和调用记录，初始化后返回空。"""
        self.service = service
        self.calls: list[dict] = []
        self.configs: list[dict | None] = []

    async def ainvoke(self, payload: dict, config=None) -> dict:
        """返回追加了 AI 回复的历史，并模拟生成修改器。"""
        self.calls.append(payload)
        self.configs.append(config)
        messages = list(payload["messages"])
        if len(self.calls) == 1:
            self.service.modifiers.append(
                ModifierDefinition(
                    workspace_id="workspace-1",
                    name="金币修改器",
                    fields=(
                        ModifierField(
                            key="gold",
                            label="金币",
                            value_type=ModifierValueType.INTEGER,
                        ),
                    ),
                )
            )
        messages.append(
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "scan_game_value",
                        "args": {"value": "500"},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            )
        )
        messages.append(
            ToolMessage(
                content="状态：ambiguous（候选不唯一）\n摘要：候选 37 个，需要玩家改变数值",
                tool_call_id="call-1",
                name="scan_game_value",
            )
        )
        messages.append(AIMessage(content="已找到金币，请到右侧输入新数值。"))
        return {"messages": messages}


class GameAgentBuilderTest(unittest.TestCase):
    """验证自定义模型 URL 和密钥传给 LangChain 客户端。"""

    def test_custom_url_is_passed_to_chat_model(self) -> None:
        """检查模型标识、URL、Key 均正确传入，并返回空。"""
        settings = ModelSettings(
            preset_id="custom",
            display_name="my-model",
            model_name="my-model",
            base_url="https://example.com/v1",
        )
        fake_agent = object()
        with (
            patch("universal_modifier.infrastructure.agent.runtime.game_agent.ChatOpenAI") as model_class,
            patch(
                "universal_modifier.infrastructure.agent.runtime.game_agent.create_agent",
                return_value=fake_agent,
            ) as create_agent_function,
        ):
            result = default_agent_builder(settings, "sk-test", [])
        self.assertIs(result, fake_agent)
        model_class.assert_called_once_with(
            model="my-model",
            api_key="sk-test",
            base_url="https://example.com/v1",
            timeout=120,
            max_retries=1,
        )
        self.assertEqual(create_agent_function.call_args.kwargs["tools"], [])

    def test_extra_context_is_appended_to_system_prompt(self) -> None:
        """检查自动带出的历史记录被拼进系统提示，空内容时不追加。"""
        settings = ModelSettings(
            preset_id="custom",
            display_name="my-model",
            model_name="my-model",
            base_url="https://example.com/v1",
        )
        with (
            patch("universal_modifier.infrastructure.agent.runtime.game_agent.ChatOpenAI"),
            patch(
                "universal_modifier.infrastructure.agent.runtime.game_agent.create_agent",
                return_value=object(),
            ) as create_agent_function,
        ):
            default_agent_builder(settings, "sk-test", [], "## 本轮自动带出的历史记录")
            with_context = create_agent_function.call_args.kwargs["system_prompt"]
            default_agent_builder(settings, "sk-test", [], "")
            without_context = create_agent_function.call_args.kwargs["system_prompt"]
        self.assertIn("制作助手", with_context)
        self.assertTrue(with_context.endswith("## 本轮自动带出的历史记录"))
        self.assertNotIn("本轮自动带出的历史记录", without_context)


class ChatModelOptionsTest(unittest.TestCase):
    """验证生成参数只发给认识它们的服务商。"""

    def test_deepseek_preset_sends_thinking_options(self) -> None:
        """检查 DeepSeek 预设带上思考开关、强度和输出上限。"""
        settings = ModelSettings(
            preset_id="deepseek-flash",
            display_name="deepseek-flash",
            model_name="deepseek-flash",
            base_url="https://api.deepseek.com",
            reasoning_effort="max",
            max_output_tokens=2048,
            context_messages=24,
        )
        options = chat_model_options(settings, "sk-test")
        self.assertEqual(options["max_tokens"], 2048)
        self.assertEqual(options["extra_body"]["thinking"], {"type": "enabled"})
        self.assertEqual(options["extra_body"]["reasoning_effort"], "max")

    def test_disabled_thinking_omits_effort(self) -> None:
        """检查关闭思考时不再下发强度，避免被服务端当成开启。"""
        settings = ModelSettings(
            preset_id="deepseek-flash",
            display_name="deepseek-flash",
            model_name="deepseek-flash",
            base_url="https://api.deepseek.com",
            thinking_enabled=False,
            max_output_tokens=0,
        )
        options = chat_model_options(settings, "sk-test")
        self.assertNotIn("max_tokens", options)
        self.assertEqual(options["extra_body"]["thinking"], {"type": "disabled"})
        self.assertNotIn("reasoning_effort", options["extra_body"])

    def test_custom_model_gets_no_extra_body(self) -> None:
        """检查自定义模型不附加服务商私有字段。"""
        settings = ModelSettings(
            preset_id="custom",
            display_name="my-model",
            model_name="my-model",
            base_url="https://example.com/v1",
        )
        options = chat_model_options(settings, "sk-test")
        self.assertNotIn("extra_body", options)
        self.assertNotIn("max_tokens", options)


class FakeStreamingAgent:
    """模拟 LangGraph 消息和状态双流。"""

    async def astream(self, payload, **_kwargs):
        """先产生文本增量，再产生最终状态。"""
        chunk = AIMessageChunk(content="正在查找。")
        yield {"type": "messages", "data": (chunk, {})}
        final_messages = [
            *payload["messages"],
            AIMessage(content="正在查找。已找到方法。"),
        ]
        yield {"type": "values", "data": {"messages": final_messages}}


class GameAgentSessionTest(unittest.IsolatedAsyncioTestCase):
    """验证会话保留历史并识别本轮新修改器。"""

    async def test_streams_tokens_before_final_reply(self) -> None:
        """检查流式增量先回调、最终回复完整，并返回空。"""
        service = FakeGameService()
        toolkit = SimpleNamespace(tools=[], service=service)

        def streaming_builder(settings, key, tools, extra_context):
            """返回模拟流式 Agent。"""
            return FakeStreamingAgent()

        session = GameAgentSession(toolkit, agent_builder=streaming_builder)
        tokens: list[str] = []
        result = await session.send(
            "帮我找数值",
            ModelSettings.from_preset(MODEL_PRESETS[0]),
            "sk-test",
            on_token=tokens.append,
        )
        self.assertEqual("".join(tokens), "正在查找。")
        self.assertIn("已找到方法", result.reply)
        self.assertIsNone(result.modifier)

    async def test_injects_memory_context_into_agent_builder(self) -> None:
        """检查相关经验自动交给 Agent，不依赖模型主动检索。"""
        contexts: list[str] = []

        class MemoryService(FakeGameService):
            """返回固定历史记录的模拟服务。"""

            def build_memory_context(self, user_input: str) -> str:
                """按输入返回测试用历史记录。"""
                return f"历史记录：{user_input}"

        service = MemoryService()
        toolkit = SimpleNamespace(tools=[], service=service)
        agent = FakeAgent(service)

        def builder(settings, api_key, tools, extra_context):
            """记录自动注入的上下文并返回模拟 Agent。"""
            contexts.append(extra_context)
            return agent

        session = GameAgentSession(toolkit, agent_builder=builder)
        await session.send(
            "帮我改金币", ModelSettings.from_preset(MODEL_PRESETS[0]), "sk-test"
        )
        self.assertEqual(contexts, ["历史记录：帮我改金币"])

    async def test_memory_failure_does_not_block_the_turn(self) -> None:
        """检查记忆读取异常时对话仍然继续。"""

        class BrokenService(FakeGameService):
            """读取记忆时抛出异常的模拟服务。"""

            def build_memory_context(self, user_input: str) -> str:
                """模拟记忆存储损坏。"""
                raise RuntimeError("记忆文件损坏")

        service = BrokenService()
        toolkit = SimpleNamespace(tools=[], service=service)
        agent = FakeAgent(service)

        def builder(settings, api_key, tools, extra_context):
            """确认注入内容为空后返回模拟 Agent。"""
            self.assertEqual(extra_context, "")
            return agent

        session = GameAgentSession(toolkit, agent_builder=builder)
        result = await session.send(
            "改金币", ModelSettings.from_preset(MODEL_PRESETS[0]), "sk-test"
        )
        self.assertIn("右侧", result.reply)

    async def test_sends_history_and_detects_new_modifier(self) -> None:
        """检查第二轮包含历史且不重复返回旧修改器，并返回空。"""
        service = FakeGameService()
        toolkit = SimpleNamespace(tools=[], service=service)
        fake_agent = FakeAgent(service)

        def builder(settings, api_key, tools, extra_context):
            """返回固定模拟 Agent，记录模型参数。"""
            self.assertEqual(api_key, "sk-test")
            self.assertTrue(settings.model_name)
            return fake_agent

        callback = object()
        session = GameAgentSession(
            toolkit,
            agent_builder=builder,
            callbacks=[callback],
        )
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])
        first: AgentTurnResult = await session.send("我想修改金币", settings, "sk-test")
        self.assertIsNotNone(first.modifier)
        self.assertIn("右侧", first.reply)

        second: AgentTurnResult = await session.send("当前有 500", settings, "sk-test")
        self.assertIsNone(second.modifier)
        second_messages = fake_agent.calls[1]["messages"]
        self.assertIsInstance(second_messages[0], HumanMessage)
        self.assertGreaterEqual(len(second_messages), 3)
        self.assertFalse(any(isinstance(item, ToolMessage) for item in second_messages))
        self.assertIs(fake_agent.configs[0]["callbacks"][0], callback)

    def test_meter_reports_usage_and_duplicate_calls_without_guessing(self):
        from universal_modifier.infrastructure.agent.runtime.turn_metrics import TurnMeter
        meter = TurnMeter()
        for i in range(2):
            meter.on_tool_start({"name": "test"}, "same", run_id=i)
            meter.on_tool_end("ok", run_id=i)
        message = AIMessage(content="done", usage_metadata={
            "input_tokens": 20, "output_tokens": 3, "total_tokens": 23,
        })
        stats = meter.snapshot([message, message])
        self.assertEqual((stats.input_tokens, stats.output_tokens), (40, 6))
        self.assertEqual((stats.tool_calls, stats.repeats), (2, 1))
        self.assertIsNone(meter.snapshot([message, AIMessage(content="")]).input_tokens)

    async def test_ui_context_does_not_pollute_retrieval_or_history(self) -> None:
        service = FakeGameService()
        queries = []
        service.build_memory_context = lambda text: queries.append(text) or ""
        agent = FakeAgent(service)
        enabled = []
        def build(settings, key, tools, context):
            enabled.append(bool(tools))
            self.assertIn("持久修改器", context)
            return agent
        toolkit = SimpleNamespace(tools=[SimpleNamespace(name="search_game_info")], service=service)
        session = GameAgentSession(toolkit, agent_builder=build)
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])
        turn = TurnContext("persistent", "金币记录")
        await session.send("帮我改血量", settings, "test", turn_context=turn)
        await session.send("现在是 420", replace(settings, web_search_enabled=True), "test", turn_context=turn)
        self.assertEqual(enabled, [False, True])
        self.assertEqual(queries, ["帮我改血量", "帮我改血量"])
        self.assertEqual(agent.calls[1]["messages"][0].content, "帮我改血量")
        self.assertEqual(session.task_state.last_observation, "420")
        self.assertEqual(session.task_state.goal, "帮我改血量")
        session.reset_dialogue()
        self.assertFalse(session.task_state.goal or session.task_state.last_observation)
        self.assertEqual(session.task_state.intent, "persistent")

    async def test_history_stays_bounded_when_no_new_modifier_is_created(self) -> None:
        service = FakeGameService()
        toolkit = SimpleNamespace(tools=[], service=service)
        agent = FakeAgent(service)
        session = GameAgentSession(toolkit, agent_builder=lambda *_args: agent)
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])

        for index in range(11):
            await session.send(f"第 {index} 条消息", settings, "sk-test")

        messages = agent.calls[-1]["messages"]
        self.assertEqual(len(messages), MAX_CONTEXT_MESSAGES + 1)
        self.assertEqual(messages[0].content, "第 2 条消息")
        self.assertEqual(messages[-1].content, "第 10 条消息")
        self.assertFalse(any(isinstance(message, ToolMessage) for message in messages))


class FakeBudget:
    """记录每轮预算重置次数的模拟预算。"""

    def __init__(self) -> None:
        """从零次重置开始，初始化后返回空。"""
        self.begin_calls = 0

    def begin_task(self) -> None:
        """记录一次重置，完成后返回空。"""
        self.begin_calls += 1


class TraceService(FakeGameService):
    """带工作区和进度快照的模拟服务。"""

    def __init__(self) -> None:
        """创建固定工作区和进度快照，初始化后返回空。"""
        super().__init__()
        self.workspace = SimpleNamespace(id="workspace-trace")
        self.snapshot_calls = 0

    def progress_snapshot(self) -> dict[str, object]:
        """返回已侦察、已选路线的固定进度，用于验证注入内容。"""
        self.snapshot_calls += 1
        return {
            "inspected": True,
            "planned": True,
            "route": "memory_scan",
            "scan_summary": "上次的扫描还留着：int32 数值 500，候选 37 个。",
            "tried_routes": ["save_file"],
        }

    def build_memory_context(self, user_input: str) -> str:
        """返回空记忆，确保断言只命中任务进度。"""
        return ""

    def start_new_run(self) -> tuple[int, int]:
        """模拟清空上一局数据，返回清除数量。"""
        return 0, 0


class ToolTraceParsingTest(unittest.TestCase):
    """验证工具返回文本被压缩成状态和摘要。"""

    def test_status_and_summary_are_split(self) -> None:
        """检查标准两行格式被正确拆分。"""
        status, summary = split_tool_status(
            "状态：ambiguous（候选不唯一）\n摘要：候选 37 个\n下一步：让玩家改变数值"
        )
        self.assertEqual(status, "ambiguous")
        self.assertEqual(summary, "候选 37 个")

    def test_plain_text_falls_back_to_first_line(self) -> None:
        """检查没有状态前缀的工具返回也有可读摘要。"""
        status, summary = split_tool_status("游戏正在运行\n进程：game.exe")
        self.assertEqual(status, "")
        self.assertEqual(summary, "游戏正在运行")

    def test_open_question_keeps_last_question(self) -> None:
        """检查只取最后一句问句作为待确认问题。"""
        self.assertEqual(
            open_question_from_reply("先确认一下。你现在画面上的金币是多少？"),
            "你现在画面上的金币是多少？",
        )
        self.assertEqual(open_question_from_reply("已经改好了。"), "")


class TaskStateTurnTest(unittest.IsolatedAsyncioTestCase):
    """验证任务进度跨轮传递，而不是靠纯文本历史猜测。"""

    async def test_tool_trace_is_injected_into_next_turn(self) -> None:
        """检查上一轮工具状态和摘要出现在下一轮系统提示里。"""
        service = TraceService()
        budget = FakeBudget()
        toolkit = SimpleNamespace(tools=[], service=service, budget=budget)
        agent = FakeAgent(service)
        contexts: list[str] = []

        def builder(settings, api_key, tools, extra_context):
            """记录每轮注入的上下文并返回模拟 Agent。"""
            contexts.append(extra_context)
            return agent

        session = GameAgentSession(toolkit, agent_builder=builder)
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])
        await session.send("我想改金币", settings, "sk-test")
        await session.send("现在有 500", settings, "sk-test")

        self.assertEqual(contexts[0], "")
        self.assertIn("scan_game_value", contexts[1])
        self.assertIn("候选 37 个", contexts[1])
        self.assertIn("memory_scan", contexts[1])
        self.assertIn("save_file", contexts[1])

    async def test_budget_resets_on_every_turn(self) -> None:
        """检查每次用户消息都会重置工具预算，避免整个会话被累计次数锁死。"""
        service = TraceService()
        budget = FakeBudget()
        toolkit = SimpleNamespace(tools=[], service=service, budget=budget)
        agent = FakeAgent(service)
        session = GameAgentSession(toolkit, agent_builder=lambda *_args: agent)
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])

        await session.send("第一步", settings, "sk-test")
        await session.send("第二步", settings, "sk-test")
        await session.send("第三步", settings, "sk-test")

        self.assertEqual(budget.begin_calls, 3)

    async def test_task_state_is_persisted_and_restored(self) -> None:
        """检查任务进度写入磁盘后，新会话能读回同一份进度。"""
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            service = TraceService()
            toolkit = SimpleNamespace(tools=[], service=service, budget=FakeBudget())
            agent = FakeAgent(service)
            settings = ModelSettings.from_preset(MODEL_PRESETS[0])

            session = GameAgentSession(
                toolkit,
                agent_builder=lambda *_args: agent,
                task_state_store=store,
            )
            await session.send("我想改金币", settings, "sk-test")

            restored = GameAgentSession(
                toolkit,
                agent_builder=lambda *_args: agent,
                task_state_store=store,
            )
            self.assertTrue(restored.task_state.inspected)
            self.assertEqual(restored.task_state.route, "memory_scan")
            self.assertEqual(len(restored.task_state.tool_trace), 1)

    async def test_note_interrupted_keeps_progress_for_next_turn(self) -> None:
        """检查中断后进度仍保留，并把「没做完」带进下一轮提示。"""
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            service = TraceService()
            toolkit = SimpleNamespace(tools=[], service=service, budget=FakeBudget())
            session = GameAgentSession(
                toolkit,
                agent_builder=lambda *_args: FakeAgent(service),
                task_state_store=store,
            )
            session.note_interrupted()

            self.assertTrue(session.task_state.interrupted)
            self.assertEqual(session.task_state.route, "memory_scan")
            self.assertIn("没有做完", session.task_state.render())
            self.assertIsNotNone(store.load("workspace-trace"))

    async def test_new_run_clears_saved_state(self) -> None:
        """检查开始新对局会删除旧的进度文件。"""
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            service = TraceService()
            toolkit = SimpleNamespace(tools=[], service=service, budget=FakeBudget())
            session = GameAgentSession(
                toolkit,
                agent_builder=lambda *_args: FakeAgent(service),
                task_state_store=store,
            )
            session.start_new_run()
            self.assertTrue(session.task_state.is_empty())
            self.assertIsNone(store.load("workspace-trace"))


if __name__ == "__main__":
    unittest.main()
