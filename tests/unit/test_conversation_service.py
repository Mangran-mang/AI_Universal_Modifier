"""对话应用服务的单元测试。"""

import unittest

from universal_modifier.application.services.conversation_service import ConversationService
from universal_modifier.domain.models.conversation import ChatMessage, MessageRole
from universal_modifier.domain.ports.agent import AgentReply, AgentRequest


class FakeMemory:
    """使用内存列表模拟对话存储。"""

    def __init__(self) -> None:
        """创建空消息列表，初始化后返回空。"""
        self.messages: list[ChatMessage] = []

    async def append(self, message: ChatMessage) -> None:
        """追加一条测试消息，完成后返回空。"""
        self.messages.append(message)

    async def load(self, session_id: str, limit: int | None = None) -> list[ChatMessage]:
        """读取测试会话，并返回筛选后的消息列表。"""
        messages = [item for item in self.messages if item.session_id == session_id]
        return messages[-limit:] if limit is not None else messages

    async def clear(self, session_id: str) -> None:
        """清空测试会话，完成后返回空。"""
        self.messages = [item for item in self.messages if item.session_id != session_id]


class FakeAgent:
    """返回固定结果的测试智能体。"""

    async def run(self, request: AgentRequest) -> AgentReply:
        """根据测试输入构造并返回智能体回复。"""
        return AgentReply(content=f"已处理：{request.user_input}", generated_modifier_id="修改器-1")


class ConversationServiceTest(unittest.IsolatedAsyncioTestCase):
    """验证对话服务的消息保存顺序。"""

    async def test_send_message_persists_both_sides(self) -> None:
        """检查用户和智能体消息均被保存，并返回空。"""
        memory = FakeMemory()
        service = ConversationService(agent=FakeAgent(), memory=memory)

        reply = await service.send_message("会话-1", "  把金币改成一百  ", "工作区-1")

        self.assertEqual(reply.role, MessageRole.ASSISTANT)
        self.assertEqual(reply.metadata["generated_modifier_id"], "修改器-1")
        history = await service.get_history("会话-1")
        self.assertEqual([item.role for item in history], [MessageRole.USER, MessageRole.ASSISTANT])
        self.assertEqual(history[0].content, "把金币改成一百")


if __name__ == "__main__":
    unittest.main()
