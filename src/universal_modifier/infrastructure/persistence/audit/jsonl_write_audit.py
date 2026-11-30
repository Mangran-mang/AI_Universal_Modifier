"""把每次游戏内存写入追加到本地 JSONL 审计日志。"""

import json
import threading
from pathlib import Path

from universal_modifier.domain.models.audit import WriteAuditEvent

_FILE_LOCK = threading.Lock()
MAX_LOG_BYTES = 5 * 1024 * 1024
MAX_DETAIL_LENGTH = 500


class JsonlWriteAuditLog:
    """按行记录写入发起方、目标字段、结果和耗时。"""

    def __init__(self, log_path: Path) -> None:
        """保存日志路径并确保目录存在，初始化后返回空。"""
        self._log_path = log_path
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, event: WriteAuditEvent) -> None:
        """追加一条写入审计记录，写入失败时静默跳过。"""
        record = {
            "时间": event.recorded_at.isoformat(timespec="seconds"),
            "事件": "内存写入",
            "工作区": event.workspace_id,
            "修改器": event.modifier_id,
            "发起方": event.channel.value,
            "目标": event.target_description,
            "进程号": event.process_id,
            "字段": list(event.requested_fields),
            "目标值": event.requested_values[:MAX_DETAIL_LENGTH],
            "地址数": event.address_count,
            "成功": event.success,
            "说明": event.detail[:MAX_DETAIL_LENGTH],
            "耗时毫秒": event.duration_ms,
        }
        try:
            with _FILE_LOCK:
                self._rotate()
                with self._log_path.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            return

    def _rotate(self) -> None:
        """日志超过上限时改名归档一份，完成后返回空。"""
        if self._log_path.exists() and self._log_path.stat().st_size > MAX_LOG_BYTES:
            self._log_path.replace(
                self._log_path.with_name(self._log_path.name + ".1")
            )
