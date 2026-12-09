"""为单个游戏组装带工具日志的异步 LangChain Agent 会话。"""

from pathlib import Path

from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.config.paths import data_directory
from universal_modifier.infrastructure.agent.runtime.game_agent import GameAgentSession
from universal_modifier.infrastructure.agent.runtime.tool_activity_logger import ToolActivityLogger
from universal_modifier.infrastructure.persistence.tasks.task_state_store import (
    JsonTaskStateRepository,
)
from universal_modifier.bootstrap.tool_container import build_game_toolkit


def agent_data_directory() -> Path:
    """定位 Agent 默认本地数据目录，返回绝对路径。"""
    return data_directory()


def build_game_agent_session(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> GameAgentSession:
    """为指定游戏创建带工具日志的 Agent 会话，返回会话对象。"""
    data_root = data_directory or agent_data_directory()
    toolkit = build_game_toolkit(workspace, data_root)
    logger = ToolActivityLogger(data_root / "日志" / "工具调用.jsonl")
    states = JsonTaskStateRepository(data_root / "任务状态")
    return GameAgentSession(toolkit, callbacks=[logger], task_state_store=states)
