"""记录 AI 工具调用过程和异常，写入本地 JSONL 日志。"""

import json
import re
import threading
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler

_FILE_LOCK = threading.Lock()
SECRET_PATTERN = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")
MAX_TEXT_LENGTH = 800
MAX_LOG_BYTES = 5 * 1024 * 1024


class ToolActivityLogger(BaseCallbackHandler):
    """把每次工具开始、结束和错误写入脱敏日志文件。"""

    raise_error = False

    def __init__(self, log_path: Path) -> None:
        """设置日志文件路径并准备运行记录，初始化后返回空。"""
        self._log_path = log_path
        self._starts: dict[str, tuple[str, float]] = {}
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        """记录工具调用开始和脱敏参数，写入完成后返回空。"""
        tool_name = str(serialized.get("name", "未知工具"))
        self._starts[str(run_id)] = (tool_name, time.perf_counter())
        self._append(
            {
                "事件": "开始",
                "工具": tool_name,
                "运行ID": str(run_id),
                "参数": self._sanitize(inputs if inputs is not None else input_str),
            }
        )

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        """记录工具成功结束、耗时和结果摘要，写入后返回空。"""
        tool_name, started = self._starts.pop(str(run_id), ("未知工具", time.perf_counter()))
        content = getattr(output, "content", output)
        self._append(
            {
                "事件": "结束",
                "工具": tool_name,
                "运行ID": str(run_id),
                "耗时毫秒": int((time.perf_counter() - started) * 1000),
                "结果": self._sanitize(content),
            }
        )

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        """记录工具异常、耗时和脱敏错误信息，写入后返回空。"""
        tool_name, started = self._starts.pop(str(run_id), ("未知工具", time.perf_counter()))
        self._append(
            {
                "事件": "错误",
                "工具": tool_name,
                "运行ID": str(run_id),
                "耗时毫秒": int((time.perf_counter() - started) * 1000),
                "错误": self._sanitize(str(error)),
            }
        )

    def log_agent_error(self, error: BaseException) -> None:
        """记录 Agent 整体异常和堆栈，写入完成后返回空。"""
        stack_text = "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )
        self._append(
            {
                "事件": "智能体错误",
                "错误": self._sanitize(str(error)),
                "堆栈": self._sanitize(stack_text),
            }
        )

    def _sanitize(self, value: Any) -> Any:
        """递归截断并脱敏日志值，返回可安全写入的值。"""
        if isinstance(value, dict):
            return {
                str(key): self._sanitize(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [self._sanitize(item) for item in value[:20]]
        if isinstance(value, str):
            cleaned = SECRET_PATTERN.sub("[密钥已脱敏]", value)
            if len(cleaned) > MAX_TEXT_LENGTH:
                return cleaned[:MAX_TEXT_LENGTH] + "……[已截断]"
            return cleaned
        if value is None or isinstance(value, (int, float, bool)):
            return value
        return self._sanitize(str(value))

    def _append(self, entry: dict[str, Any]) -> None:
        """追加一条 JSONL 日志，写入完成后返回空。"""
        record = {
            "时间": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
            **entry,
        }
        try:
            with _FILE_LOCK:
                if self._log_path.exists() and self._log_path.stat().st_size > MAX_LOG_BYTES:
                    self._log_path.replace(self._log_path.with_name(self._log_path.name + ".1"))
                with self._log_path.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            return
