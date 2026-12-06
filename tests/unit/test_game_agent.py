"""LangChain Agent 会话历史和修改器输出测试。"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings
from universal_modifier.infrastructure.agent.runtime.game_agent import (
    AgentTurnResult,
    GameAgentSession,
    default_agent_builder,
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
        messages.append(ToolMessage(content="内部扫描结果", tool_call_id="call-1"))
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


if __name__ == "__main__":
    unittest.main()
