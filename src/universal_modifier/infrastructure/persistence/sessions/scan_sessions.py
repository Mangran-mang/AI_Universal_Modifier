"""把扫描会话写入本地 JSON，让应用重启后还能接着筛选。

只保存候选数量在可接受范围内的会话；候选过多时本来也该让玩家换一个
更独特的数值，保存下来没有意义，反而会让文件变得很大。
"""

import json
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from universal_modifier.domain.models.memory_scan import (
    MemoryValueType,
    ScanCandidate,
    ScanSession,
)

_FILE_LOCK = threading.Lock()
MAX_PERSISTED_CANDIDATES = 3000
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_AGE = timedelta(days=1)
MAX_FILES = 20
SESSION_NAME_PATTERN = re.compile(r"^[0-9a-zA-Z_\-]{1,64}$")


class JsonScanSessionRepository:
    """每个扫描会话一个 JSON 文件，按标识读写并支持过期清理。"""

    def __init__(self, directory: Path) -> None:
        """确定扫描会话目录并清理过期文件，初始化后返回空。"""
        self._directory = directory
        self._directory.mkdir(parents=True, exist_ok=True)
        self._prune()

    def save(self, session: ScanSession) -> None:
        """保存扫描会话，候选过多或无法写入时直接跳过。"""
        if not SESSION_NAME_PATTERN.match(session.id):
            return
        path = self._path_for(session.id)
        if len(session.candidates) > MAX_PERSISTED_CANDIDATES:
            path.unlink(missing_ok=True)
            return
        payload = {
            "id": session.id,
            "workspace_id": session.workspace_id,
            "process_id": session.process_id,
            "process_created_at": session.process_created_at,
            "value_type": session.value_type.value,
            "target_value": session.target_value,
            "created_at": session.created_at.isoformat(),
            "candidates": [
                [candidate.address, candidate.value]
                for candidate in session.candidates
            ],
        }
        text = json.dumps(payload, ensure_ascii=False)
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            path.unlink(missing_ok=True)
            return
        with _FILE_LOCK:
            try:
                path.write_text(text, encoding="utf-8")
            except OSError:
                return

    def get(self, session_id: str) -> ScanSession | None:
        """按标识读取扫描会话，文件缺失或过期时返回空值。"""
        if not SESSION_NAME_PATTERN.match(session_id):
            return None
        path = self._path_for(session_id)
        if not path.is_file():
            return None
        if self._is_expired(path):
            path.unlink(missing_ok=True)
            return None
        with _FILE_LOCK:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
        return self._to_session(data)

    def latest_for_workspace(self, workspace_id: str) -> ScanSession | None:
        """返回指定游戏最近一次可恢复的扫描会话，没有时返回空值。"""
        sessions: list[ScanSession] = []
        for path in self._session_files():
            with _FILE_LOCK:
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
            session = self._to_session(data)
            if session is not None and session.workspace_id == workspace_id:
                sessions.append(session)
        if not sessions:
            return None
        sessions.sort(key=lambda item: item.created_at, reverse=True)
        return sessions[0]

    def clear_for_workspace(self, workspace_id: str) -> int:
        """删除指定游戏的全部扫描文件，返回删除数量。"""
        removed = 0
        for path in self._session_files():
            with _FILE_LOCK:
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    path.unlink(missing_ok=True)
                    removed += 1
                    continue
            if str(data.get("workspace_id", "")) != workspace_id:
                continue
            path.unlink(missing_ok=True)
            removed += 1
        return removed

    def _to_session(self, data: object) -> ScanSession | None:
        """把 JSON 字典还原成扫描会话，字段非法时返回空值。"""
        if not isinstance(data, dict):
            return None
        try:
            raw_candidates = data["candidates"]
            if not isinstance(raw_candidates, list):
                return None
            candidates = tuple(
                ScanCandidate(address=int(item[0]), value=item[1])
                for item in raw_candidates
                if isinstance(item, (list, tuple)) and len(item) == 2
            )
            created_at = datetime.fromisoformat(str(data["created_at"]))
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            created_raw = data.get("process_created_at")
            return ScanSession(
                id=str(data["id"]),
                workspace_id=str(data["workspace_id"]),
                process_id=int(data["process_id"]),
                value_type=MemoryValueType(str(data["value_type"])),
                target_value=data["target_value"],
                candidates=candidates,
                process_created_at=(
                    float(created_raw) if created_raw is not None else None
                ),
                created_at=created_at,
            )
        except (KeyError, TypeError, ValueError, IndexError):
            return None

    def _prune(self) -> None:
        """删除过期和超出数量的扫描文件，完成后返回空。"""
        files = self._session_files()
        fresh: list[tuple[float, Path]] = []
        for path in files:
            try:
                modified = path.stat().st_mtime
            except OSError:
                continue
            if self._is_expired(path):
                path.unlink(missing_ok=True)
                continue
            fresh.append((modified, path))
        if len(fresh) <= MAX_FILES:
            return
        fresh.sort()
        for _modified, path in fresh[: len(fresh) - MAX_FILES]:
            path.unlink(missing_ok=True)

    def _is_expired(self, path: Path) -> bool:
        """判断文件是否超过保留时长，返回布尔值。"""
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        except OSError:
            return True
        return datetime.now(timezone.utc) - modified > MAX_AGE

    def _session_files(self) -> list[Path]:
        """列出目录下的扫描会话文件，返回路径列表。"""
        try:
            return [
                path
                for path in self._directory.glob("*.json")
                if SESSION_NAME_PATTERN.match(path.stem)
            ]
        except OSError:
            return []

    def _path_for(self, session_id: str) -> Path:
        """返回指定标识对应的文件路径。"""
        return self._directory / f"{session_id}.json"
