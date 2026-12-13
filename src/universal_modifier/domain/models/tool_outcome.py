"""工具调用统一状态码，以及带下一步建议的结构化错误。"""

from enum import StrEnum


class ToolStatus(StrEnum):
    """定义工具返回给模型的状态码。"""

    OK = "ok"
    NEED_OBSERVATION = "need_observation"
    AMBIGUOUS = "ambiguous"
    NO_PERSISTENT_RULE = "no_persistent_rule"
    STALE_CONTEXT = "stale_context"
    UNSUPPORTED = "unsupported"
    INVALID_INPUT = "invalid_input"
    WRITE_FAILED = "write_failed"
    BUDGET_EXCEEDED = "budget_exceeded"
    INTERNAL_ERROR = "internal_error"


STATUS_LABELS: dict[ToolStatus, str] = {
    ToolStatus.OK: "成功",
    ToolStatus.NEED_OBSERVATION: "需要玩家观察游戏画面",
    ToolStatus.AMBIGUOUS: "候选不唯一",
    ToolStatus.NO_PERSISTENT_RULE: "当前条目没有可复用规则",
    ToolStatus.STALE_CONTEXT: "游戏或对局已经变化",
    ToolStatus.UNSUPPORTED: "当前没有可用的修改路线",
    ToolStatus.INVALID_INPUT: "输入不合法",
    ToolStatus.WRITE_FAILED: "写入没有成功",
    ToolStatus.BUDGET_EXCEEDED: "本任务调用次数或重复次数超限",
    ToolStatus.INTERNAL_ERROR: "内部错误",
}


class ToolError(ValueError):
    """携带状态码和下一步建议的工具错误。

    继承值错误是为了让既有的 except (ValueError, RuntimeError, OSError)
    分支和调用方断言继续生效，避免遗漏新的异常类型。
    """

    def __init__(
        self,
        status: ToolStatus,
        message: str,
        next_step: str = "",
    ) -> None:
        """保存状态码、说明和下一步建议，初始化后返回空。"""
        super().__init__(message)
        self.status = status
        self.next_step = next_step


def format_tool_status(
    status: ToolStatus,
    summary: str,
    next_step: str = "",
) -> str:
    """把状态、摘要和下一步渲染成模型可读文本，返回多行字符串。"""
    lines = [
        f"状态：{status.value}（{STATUS_LABELS[status]}）",
        f"摘要：{summary}",
    ]
    if next_step:
        lines.append(f"下一步：{next_step}")
    return "\n".join(lines)
