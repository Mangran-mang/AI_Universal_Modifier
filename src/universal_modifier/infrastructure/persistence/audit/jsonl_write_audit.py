"""把每次游戏内存写入追加到本地 JSONL 审计日志。"""

import json
import threading
from pathlib import Path

from universal_modifier.domain.models.audit import WriteAuditEvent
from universal_modifier.domain.models.write_manifest import WriteManifestEntry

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
            "事件": "文件写入" if event.target_path else "内存写入",
            "工作区": event.workspace_id,
            "游戏": event.workspace_name,
            "修改器": event.modifier_id,
            "发起方": event.channel.value,
            "目标": event.target_description,
            "路径": event.target_path,
            "备份": event.backup_path,
            "写后摘要": event.target_digest,
            "备份摘要": event.backup_digest,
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

    def read_recent(self, limit: int = 200, *, files_only: bool = False) -> list[WriteManifestEntry]:
        """读取最近的写入记录，返回按时间倒序的清单条目。"""
        if not self._log_path.exists():
            return []
        try:
            text = self._log_path.read_text(encoding="utf-8")
        except OSError:
            return []
        entries: list[WriteManifestEntry] = []
        for line in reversed(text.splitlines()):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict) or (files_only and not data.get("路径")):
                continue
            fields = data.get("字段")
            entries.append(
                WriteManifestEntry(
                    recorded_at=str(data.get("时间", "")),
                    game_name=str(data.get("游戏") or data.get("工作区") or ""),
                    event=str(data.get("事件", "")),
                    workspace_id=str(data.get("工作区", "")),
                    target_digest=str(data.get("写后摘要", "")),
                    backup_digest=str(data.get("备份摘要", "")),
                    target_path=str(data.get("路径", "")),
                    backup_path=str(data.get("备份", "")),
                    fields=tuple(str(item) for item in fields)
                    if isinstance(fields, list)
                    else (),
                    values=str(data.get("目标值", "")),
                    success=bool(data.get("成功", False)),
                    detail=str(data.get("说明", "")),
                )
            )
            if len(entries) >= max(1, limit):
                break
        return entries

    def _rotate(self) -> None:
        """日志超过上限时改名归档一份，完成后返回空。"""
        if self._log_path.exists() and self._log_path.stat().st_size > MAX_LOG_BYTES:
            self._log_path.replace(
                self._log_path.with_name(self._log_path.name + ".1")
            )
