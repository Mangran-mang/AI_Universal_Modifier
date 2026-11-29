"""供桌面或其他前端共用的对话用例。"""

from universal_modifier.domain.models.conversation import ChatMessage, MessageRole
from universal_modifier.domain.ports.agent import AgentRequest, AgentRunner
from universal_modifier.domain.ports.memory import ConversationMemory


class ConversationService:
    """协调一轮对话以及用户、智能体消息的保存。"""

    def __init__(self, agent: AgentRunner, memory: ConversationMemory) -> None:
        """注入智能体和对话记忆端口，初始化后返回空。"""
        self._agent = agent
        self._memory = memory

    async def send_message(
        self,
        session_id: str,
        user_input: str,
        workspace_id: str | None = None,
    ) -> ChatMessage:
        """处理一条用户输入，保存双方消息并返回智能体消息。"""
        content = user_input.strip()
        if not content:
            raise ValueError("用户输入不能为空")

        user_message = ChatMessage(session_id=session_id, role=MessageRole.USER, content=content)
        await self._memory.append(user_message)
        reply = await self._agent.run(
            AgentRequest(session_id=session_id, user_input=content, workspace_id=workspace_id)
        )
        metadata = {}
        if reply.generated_modifier_id is not None:
            metadata["generated_modifier_id"] = reply.generated_modifier_id

        assistant_message = ChatMessage(
            session_id=session_id,
            role=MessageRole.ASSISTANT,
            content=reply.content,
            metadata=metadata,
        )
        await self._memory.append(assistant_message)
        return assistant_message

    async def get_history(self, session_id: str, limit: int | None = None) -> list[ChatMessage]:
        """读取指定会话历史，并返回按时间排序的消息列表。"""
        return await self._memory.load(session_id, limit=limit)

    async def clear_history(self, session_id: str) -> None:
        """清空指定会话历史，完成后返回空。"""
        await self._memory.clear(session_id)
