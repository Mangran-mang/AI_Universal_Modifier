"""跨轮次保存的任务进度状态。

这个模型的用途只有一个：让下一轮对话知道上一轮真正做到哪里，不必靠
聊天记录里的自然语言去猜。它只记录程序能确定的事实（做过几次侦察、
用过哪条路线、扫描还剩多少候选、上一轮每个工具返回了什么状态），
不记录模型的推测。
"""

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from universal_modifier.domain.models.common import utc_now

TASK_STATE_SCHEMA_VERSION = 2
# 注入系统提示的轨迹条数上限，太多会挤占本轮的工具结果预算。
MAX_TRACE_ENTRIES = 10
MAX_TRACE_SUMMARY_CHARS = 110
MAX_TRIED_ROUTES = 6
MAX_SCAN_SUMMARY_CHARS = 200
MAX_QUESTION_CHARS = 160


@dataclass(frozen=True, slots=True)
class TurnContext:
    """界面的结构化输入，不参与关键词匹配。"""

    intent: str = ""
    save_observation: str = ""

    def instructions(self) -> str:
        if self.intent == "persistent":
            return (
                "玩家选择做成持久修改器。禁止生成或应用仅本次进程有效的条目。"
                "先检查同一目标可复用的已有规则、存档、资源和官方模组。"
                "保存待验证规则后，说明右侧试用和两次独立重启验证的步骤。"
                "仅改了某份存档时说明作用范围，不能说已生成可复用修改器。"
                "没有可复用规则时，继续评估其他适用路线，确实不可行就说明原因，禁止降为单次。"
            )
        if self.intent == "single":
            return "玩家选择只改这一次。禁止修改存档、配置、数据库、资源包或模组。"
        return ""


@dataclass(frozen=True, slots=True)
class ToolTraceEntry:
    """记录一次工具调用的名称、状态和一行结果摘要。"""

    tool: str
    status: str = ""
    summary: str = ""

    def render(self) -> str:
        """渲染成一行可读轨迹，返回文本。"""
        status = f"（{self.status}）" if self.status else ""
        summary = f"：{self.summary}" if self.summary else ""
        return f"- {self.tool}{status}{summary}"

    def to_dict(self) -> dict[str, str]:
        """转换为可写入 JSON 的字典，返回字典。"""
        return {"tool": self.tool, "status": self.status, "summary": self.summary}

    @classmethod
    def from_dict(cls, data: Any) -> "ToolTraceEntry | None":
        """从字典还原一条轨迹，字段缺失或类型不对时返回空值。"""
        if not isinstance(data, dict):
            return None
        tool = data.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            return None
        status = data.get("status", "")
        summary = data.get("summary", "")
        return cls(
            tool=tool.strip()[:60],
            status=status.strip()[:40] if isinstance(status, str) else "",
            summary=summary.strip()[:MAX_TRACE_SUMMARY_CHARS]
            if isinstance(summary, str)
            else "",
        )


@dataclass(frozen=True, slots=True)
class TaskState:
    """保存一个游戏会话里尚未完成的任务进度。"""

    workspace_id: str = ""
    turns: int = 0
    intent: str = ""
    goal: str = ""
    subject: str = ""
    target_value: str = ""
    last_observation: str = ""
    effect: str = ""
    inspected: bool = False
    planned: bool = False
    route: str = ""
    scan_summary: str = ""
    open_question: str = ""
    interrupted: bool = False
    tried_routes: tuple[str, ...] = ()
    tool_trace: tuple[ToolTraceEntry, ...] = ()
    updated_at: datetime = field(default_factory=utc_now)

    def with_input(self, text: str, context: TurnContext) -> "TaskState":
        """保留玩家原话，仅将明确的当前值或追问后的数字作为观察值。"""
        explicit = re.fullmatch(r"(?:现在|当前|剩下|还剩)(?:是|为|有)?\s*([+-]?\d+(?:\.\d+)?)[。！]?", text)
        number = re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text)
        target = re.fullmatch(
            r"(?:请|帮我|我想|我要|请帮我)?(?:把|将)?([^，。！？\n]{1,32}?)(?:修改|设置|改|设)(?:为|到|成)\s*([+-]?\d+(?:\.\d+)?)[。！]?",
            text,
        )
        # 问句、模糊描述、数字反馈都不推断为新的写入目标。
        request = target or re.fullmatch(
            r"(?:请|帮我|我想|我要|请帮我)?(?:修改|改|调高|增加)([^，。！？\n]{1,32})[。！]?", text
        )
        subject = request[1].strip() if request else self.subject
        changed = bool(request and self.subject and self.subject != subject)
        observation = "" if changed else self.last_observation
        if explicit:
            observation = explicit[1]
        elif number and self.open_question and any(
            word in self.open_question for word in ("现在", "当前", "剩", "显示")
        ):
            observation = text
        return replace(
            self,
            intent=context.intent or self.intent,
            goal=text[:240] if request else self.goal or (
                text[:240] if not explicit and not number and text not in ("继续", "接着上次继续") else ""
            ),
            subject=subject,
            target_value=target[2][:48] if target else "" if changed else self.target_value,
            effect="" if request else self.effect,
            last_observation=observation[:48],
        )

    @property
    def stage(self) -> str:
        if self.interrupted:
            return "上轮中断"
        if self.effect:
            return self.effect
        if self.open_question:
            return "等待玩家回答"
        if self.scan_summary:
            return "有待核对的扫描"
        if self.planned:
            return "已查看路线"
        return "等待确认目标"

    def next_turn(
        self,
        *,
        inspected: bool | None = None,
        planned: bool | None = None,
        route: str | None = None,
        scan_summary: str | None = None,
        open_question: str | None = None,
        interrupted: bool = False,
        tried_routes: tuple[str, ...] | None = None,
        tool_trace: tuple[ToolTraceEntry, ...] | None = None,
    ) -> "TaskState":
        """返回推进一轮后的新状态，未提供的字段保持原值。

        每轮都生成新对象而不是原地修改，避免界面线程读到半更新的状态。
        """
        return replace(
            self,
            turns=self.turns + 1,
            inspected=self.inspected if inspected is None else inspected,
            planned=self.planned if planned is None else planned,
            route=self.route if route is None else route,
            scan_summary=(
                self.scan_summary
                if scan_summary is None
                else scan_summary[:MAX_SCAN_SUMMARY_CHARS]
            ),
            open_question=(
                self.open_question
                if open_question is None
                else open_question[:MAX_QUESTION_CHARS]
            ),
            interrupted=interrupted,
            tried_routes=(
                self.tried_routes if tried_routes is None else tried_routes[-MAX_TRIED_ROUTES:]
            ),
            tool_trace=(
                self.tool_trace if tool_trace is None else tool_trace[-MAX_TRACE_ENTRIES:]
            ),
            updated_at=utc_now(),
        )

    def is_empty(self) -> bool:
        """判断是否还没有任何可注入的进度，返回布尔值。"""
        return not (
            self.intent or self.goal or self.last_observation or self.effect
            or self.inspected
            or self.planned
            or self.route
            or self.scan_summary
            or self.open_question
            or self.interrupted
            or self.tried_routes
            or self.tool_trace
        )

    def render(self) -> str:
        """渲染成可拼进系统提示的进度段落，没有内容时返回空字符串。"""
        if self.is_empty():
            return ""
        lines = ["## 这个会话到目前为止的进度（程序自动记录，不是模型记忆）"]
        lines.append(f"- 当前阶段：{self.stage}")
        if self.last_observation:
            lines.append(f"- 玩家上次报出的数值：{self.last_observation}（需重新核实）")
        if self.turns:
            lines.append(f"- 已经进行 {self.turns} 轮对话")
        inspected = "已完成" if self.inspected else "未完成"
        planned = "已看过" if self.planned else "未看过"
        lines.append(f"- 游戏侦察：{inspected}；路线清单：{planned}")
        if self.route:
            lines.append(f"- 当前选定的路线：{self.route}")
        if self.tried_routes:
            lines.append(f"- 已经失败过的路线：{'、'.join(self.tried_routes)}")
        if self.scan_summary:
            lines.append(f"- 上次扫描：{self.scan_summary}")
        if self.interrupted:
            lines.append("- 上一轮没有做完（被玩家中止或调用失败），不要当成已经完成")
        if self.open_question:
            lines.append(f"- 上轮留给玩家的问题：{self.open_question}")
        if self.tool_trace:
            lines.append("- 上一轮的工具调用（按顺序）：")
            lines.extend(entry.render() for entry in self.tool_trace)
        lines.append(
            "这些是程序记录的客观状态，不代表本轮已经完成任何步骤。"
            "地址、数值和文件仍必须重新核对；玩家已经回答过的问题不要再问一遍。"
        )
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        """转换为可写入 JSON 的字典，返回字典。"""
        return {
            "version": TASK_STATE_SCHEMA_VERSION,
            "workspace_id": self.workspace_id,
            "turns": self.turns,
            "intent": self.intent,
            "goal": self.goal,
            "subject": self.subject,
            "target_value": self.target_value,
            "last_observation": self.last_observation,
            "effect": self.effect,
            "inspected": self.inspected,
            "planned": self.planned,
            "route": self.route,
            "scan_summary": self.scan_summary,
            "open_question": self.open_question,
            "interrupted": self.interrupted,
            "tried_routes": list(self.tried_routes),
            "tool_trace": [entry.to_dict() for entry in self.tool_trace],
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "TaskState | None":
        """从字典还原状态，结构不符时返回空值。"""
        if not isinstance(data, dict):
            return None
        workspace_id = data.get("workspace_id")
        if not isinstance(workspace_id, str):
            return None
        trace: list[ToolTraceEntry] = []
        raw_trace = data.get("tool_trace")
        if isinstance(raw_trace, list):
            for item in raw_trace[-MAX_TRACE_ENTRIES:]:
                entry = ToolTraceEntry.from_dict(item)
                if entry is not None:
                    trace.append(entry)
        raw_routes = data.get("tried_routes")
        routes = (
            tuple(str(item)[:60] for item in raw_routes if isinstance(item, str))
            if isinstance(raw_routes, list)
            else ()
        )
        turns = data.get("turns")
        return cls(
            workspace_id=workspace_id,
            turns=turns if isinstance(turns, int) and turns >= 0 else 0,
            intent=data.get("intent") if data.get("intent") in ("persistent", "single") else "",
            goal=str(data.get("goal") or "")[:240],
            subject=str(data.get("subject") or "")[:32],
            target_value=str(data.get("target_value") or "")[:48],
            last_observation=str(data.get("last_observation") or "")[:48],
            effect=str(data.get("effect") or "")[:48],
            inspected=bool(data.get("inspected")),
            planned=bool(data.get("planned")),
            route=str(data.get("route") or ""),
            scan_summary=str(data.get("scan_summary") or "")[:MAX_SCAN_SUMMARY_CHARS],
            open_question=str(data.get("open_question") or "")[:MAX_QUESTION_CHARS],
            interrupted=bool(data.get("interrupted")),
            tried_routes=routes[-MAX_TRIED_ROUTES:],
            tool_trace=tuple(trace),
        )
