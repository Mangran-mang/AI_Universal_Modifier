"""由 LangChain 适配器实现的智能体端口。"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class AgentRequest:
    """保存一次智能体调用所需的会话、输入和工作区。"""

    session_id: str
    user_input: str
    workspace_id: str | None = None


@dataclass(frozen=True, slots=True)
class AgentReply:
    """保存智能体文本回复和可选的修改器标识。"""

    content: str
    generated_modifier_id: str | None = None


class AgentRunner(Protocol):
    """约定应用层调用智能体的统一方式。"""

    async def run(self, request: AgentRequest) -> AgentReply:
        """执行一轮智能体任务，并返回文本回复及可选修改器标识。"""
        ...
