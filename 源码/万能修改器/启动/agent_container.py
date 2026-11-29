"""为单个游戏组装带工具日志的异步 LangChain Agent 会话。"""

from pathlib import Path

from 万能修改器.领域.模型.workspace import GameWorkspace
from 万能修改器.基础设施.智能体框架.智能体.game_agent import GameAgentSession
from 万能修改器.基础设施.智能体框架.智能体.tool_activity_logger import ToolActivityLogger
from 万能修改器.启动.tool_container import build_game_toolkit


def agent_data_directory() -> Path:
    """定位 Agent 默认本地数据目录，返回绝对路径。"""
    return Path(__file__).resolve().parents[3] / "本地数据"


def build_game_agent_session(
    workspace: GameWorkspace,
    data_directory: Path | None = None,
) -> GameAgentSession:
    """为指定游戏创建带工具日志的 Agent 会话，返回会话对象。"""
    data_root = data_directory or agent_data_directory()
    toolkit = build_game_toolkit(workspace, data_root)
    logger = ToolActivityLogger(data_root / "日志" / "工具调用.jsonl")
    return GameAgentSession(toolkit, callbacks=[logger])
