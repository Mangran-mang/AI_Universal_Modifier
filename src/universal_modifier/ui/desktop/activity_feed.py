"""每轮独立的操作事件队列。回调不接触 Qt，也不传递原始参数或工具正文。"""

import re
from dataclasses import dataclass
from pathlib import PureWindowsPath
from queue import Empty, SimpleQueue
from time import monotonic
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler

from universal_modifier.domain.models.tool_outcome import ToolStatus


_ACTIONS = {
    "get_game_status": "检查游戏状态",
    "check_game_support": "检查游戏支持情况",
    "inspect_game": "查看游戏目录与存档位置",
    "plan_route": "评估可用方案",
    "list_analysis_tools": "查看可用工具",
    "search_game_info": "查询公开游戏资料",
    "inspect_asset_container": "查看资源目录",
    "read_asset_text": "读取资源文本",
    "apply_asset_rule": "处理资源修改请求",
    "restore_asset_rule": "处理资源还原请求",
    "install_game_mod": "处理模组安装请求",
    "uninstall_game_mod": "处理模组卸载请求",
    "recall_modification_lessons": "查阅历史经验",
    "remember_failure": "记录未完成的尝试",
    "remember_modification_lesson": "整理修改经验",
    "remember_user_preference": "记录用户偏好",
    "scan_game_value": "查找游戏数值",
    "refine_scan": "核对数值变化",
    "list_config_files": "查看配置文件列表",
    "find_file_fields": "查找存档字段",
    "read_file_field": "读取文件字段",
    "preview_file_change": "预览文件改动",
    "apply_file_change": "处理文件修改请求",
    "inspect_sqlite": "查看数据库结构",
    "read_sqlite_field": "读取数据库字段",
    "preview_sqlite_change": "预览数据库改动",
    "apply_sqlite_change": "处理数据库修改请求",
    "resume_last_scan": "查看上次查找进度",
    "read_scan": "查看查找结果",
    "create_modifier": "生成修改器",
    "list_modifiers": "查看已保存的修改器",
    "validate_persistent_modifier": "验证修改器",
    "apply_modifier": "处理修改器请求",
    "run_readonly_game_command": "查看游戏信息",
    "list_experience_packs": "查看经验包列表",
    "import_experience_pack": "导入经验包",
    "export_experience_pack": "导出经验包",
}


_PRIVATE = re.compile(
    r"sk-|gh[pousr]_|github_pat_|token|password|secret|passw[do]|api[_-]?key|credential|cookie|sessionid|密钥|密码|令牌", re.I
)
_NUMBER = r"-?\d{1,12}(?:\.\d{1,8})?"


def _filename(path: str) -> str:
    name = PureWindowsPath(path).name
    if re.fullmatch(r"[\w .()-]{1,64}\.\w{1,12}", name) and not _PRIVATE.search(name):
        return name
    return ""


_FILE_TOOLS = {
    "inspect_asset_container", "read_asset_text", "apply_asset_rule", "restore_asset_rule",
    "find_file_fields", "read_file_field", "preview_file_change", "apply_file_change",
    "inspect_sqlite", "read_sqlite_field", "preview_sqlite_change", "apply_sqlite_change",
}


def _display_path(raw: object) -> str:
    """只保留普通相对文件路径。绝对路径只展示文件名。"""
    if not isinstance(raw, str) or not raw or len(raw) > 512 or not raw.isprintable():
        return ""
    path = PureWindowsPath(raw)
    if "://" in raw or ".." in path.parts or _PRIVATE.search(raw) or not _filename(raw):
        return ""
    if path.drive or path.root:
        return path.name
    if any(not re.fullmatch(r"[\w .()-]{1,80}", part) for part in path.parts):
        return ""
    return path.as_posix()


def _result_paths(name: str, lines: list[str]) -> tuple[str, ...]:
    if name not in ("list_config_files", "inspect_game", "get_game_status", "inspect_asset_container"):
        return ()
    candidates = []
    for line in lines[2:]:
        if name == "list_config_files":
            match = re.fullmatch(r"- (.+)（\d{1,12} 字节）", line)
            if match:
                candidates.append(match[1])
        elif name in ("inspect_game", "get_game_status"):
            if line.startswith(("安装目录里可编辑的文件：", "资源包或脚本容器：")):
                candidates.extend(line.split("：", 1)[1].split("（", 1)[0].split("、"))
        elif name == "inspect_asset_container" and line.startswith("- "):
            candidates.append(line[2:])
    return tuple(clean for raw in candidates if (clean := _display_path(raw)))


def _observation(name: str, lines: list[str], paths: tuple[str, ...]) -> str:
    """只提取特定工具的结构化事实。原始输出、任意文本值和绝对路径不传给视图。"""
    summary = lines[1][3:]
    if name in ("list_config_files", "inspect_game", "get_game_status"):
        details = [line[3:] for line in lines[2:] if line.startswith("引擎：")
                   and line[3:] in ("Unity", "Unreal", "Godot", "GameMaker", "RPG Maker")]
        details.extend(_filename(path) for path in paths[:3])
        return "  /  ".join(details[:3])
    if name in ("read_file_field", "read_sqlite_field"):
        pattern = (r".+ 里 ([\w.\[\]-]{1,48}) 的当前值是 " if name == "read_file_field"
                   else r"([\w.-]{1,48})（[^）]+）当前值是 ")
        match = re.fullmatch(pattern + f"({_NUMBER})", summary)
        if match and not _PRIVATE.search(summary):
            return f"{match[1]}  =  {match[2]}"
    if name == "preview_file_change" and not _PRIVATE.search(summary):
        match = re.fullmatch(rf".+：({_NUMBER}) → ({_NUMBER})", summary)
        if match:
            return f"预览  {match[1]} → {match[2]}  ·  尚未写入"
    if name == "find_file_fields":
        count = sum(bool(re.fullmatch(r".+（(?:integer|float|boolean|string)）", line)) for line in lines[2:])
        if count:
            return f"返回 {count} 个候选字段"
    return ""


def _title(name: str, inputs: dict | None) -> str:
    action = _ACTIONS.get(name)
    if not action:
        return "调用游戏工具"
    if not isinstance(inputs, dict):
        return action
    for key in ("entry", "relative_path", "container", "pack_file_path"):
        path = inputs.get(key)
        if isinstance(path, str) and (filename := _filename(path)):
            return f"{action}  ·  {filename}"
    return action


@dataclass(frozen=True, slots=True)
class ActivityEvent:
    run_id: UUID
    at: float
    title: str = ""  # 仅开始事件带标题
    status: ToolStatus | None = None
    detail: str = ""
    paths: tuple[str, ...] = ()


class ActivityFeed(BaseCallbackHandler):
    """只观察本轮回调，按调用 ID 配对并行步骤。"""

    run_inline = True

    def __init__(self, publish=None) -> None:
        self._events: SimpleQueue[ActivityEvent] = SimpleQueue()
        self.publish = publish or self._events.put
        self._tools: dict[UUID, str] = {}

    def on_tool_start(self, serialized, input_str, *, run_id, inputs=None, **kwargs):
        name = (serialized or {}).get("name", "")
        self._tools[run_id] = name
        title = _title(name, inputs)
        paths = ()
        if name in _FILE_TOOLS and isinstance(inputs, dict):
            paths = tuple(path for key in ("relative_path", "container", "entry")
                          if (path := _display_path(inputs.get(key))))
        self.publish(ActivityEvent(run_id, monotonic(), title=title, paths=paths))

    def on_tool_end(self, output, *, run_id, **kwargs):
        text = getattr(output, "content", output)
        status = None
        if getattr(output, "status", None) == "error":
            status = ToolStatus.INTERNAL_ERROR
        elif isinstance(text, str):
            match = re.match(r"\s*状态：([a-z_]+)(?:（|\s|$)", text[:96])
            if match:
                try:
                    status = ToolStatus(match[1])
                except ValueError:
                    pass
        name = self._tools.pop(run_id, "")
        detail = ""
        paths = ()
        if status in (ToolStatus.OK, ToolStatus.AMBIGUOUS) and isinstance(text, str):
            lines = text[:32768].splitlines()
            if len(lines) >= 2 and lines[1].startswith("摘要："):
                paths = _result_paths(name, lines)
                detail = _observation(name, lines, paths)
        self.publish(ActivityEvent(run_id, monotonic(), status=status, detail=detail, paths=paths))

    def on_tool_error(self, error, *, run_id, **kwargs):
        self._tools.pop(run_id, None)
        self.publish(ActivityEvent(run_id, monotonic(), status=ToolStatus.INTERNAL_ERROR))

    def drain(self) -> list[ActivityEvent]:
        batch = []
        while True:
            try:
                batch.append(self._events.get_nowait())
            except Empty:
                return batch
