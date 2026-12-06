"""用单个 JSON 文件保存跨会话生效的用户偏好。"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.common import new_id
from universal_modifier.domain.models.user_preference import (
    MAX_PREFERENCE_CHARS,
    MAX_PREFERENCES,
    UserPreference,
)

_FILE_LOCK = threading.Lock()


class JsonUserPreferenceRepository:
    """以单个 JSON 文件保存用户偏好，写入采用原子替换。"""

    def __init__(self, data_directory: Path) -> None:
        """确定偏好文件路径并创建目录，初始化后返回空。"""
        data_directory.mkdir(parents=True, exist_ok=True)
        self._path = data_directory / "用户偏好.json"

    def load(self) -> list[UserPreference]:
        """读取全部偏好，返回按创建时间正序的列表；文件损坏时返回空列表。"""
        with _FILE_LOCK:
            records, _ = self._read()
        return records

    def add(self, text: str) -> UserPreference:
        """追加一条偏好并返回记录，内容重复时返回已有记录。"""
        normalized = text.strip()[:MAX_PREFERENCE_CHARS]
        if not normalized:
            raise ValueError("偏好内容不能为空")
        with _FILE_LOCK:
            records, healthy = self._read()
            if not healthy:
                # 先留档再写，避免一次解析失败把用户历史偏好冲掉。
                self._backup_broken()
            key = normalized.casefold()
            for item in records:
                if item.normalized_text().casefold() == key:
                    return item
            record = UserPreference(text=normalized)
            records.append(record)
            self._write(records[-MAX_PREFERENCES:])
            return record

    def remove(self, preference_id: str) -> bool:
        """按标识删除一条偏好，返回是否真的删除了。"""
        with _FILE_LOCK:
            records, _ = self._read()
            remaining = [item for item in records if item.id != preference_id]
            if len(remaining) == len(records):
                return False
            self._write(remaining)
            return True

    def _read(self) -> tuple[list[UserPreference], bool]:
        """读取偏好文件，返回记录列表和文件是否完好。"""
        if not self._path.exists():
            return [], True
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return [], False
        items = payload.get("preferences") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return [], False
        records: list[UserPreference] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                text = str(item["text"]).strip()[:MAX_PREFERENCE_CHARS]
                created_at = datetime.fromisoformat(str(item["created_at"]))
            except (KeyError, TypeError, ValueError):
                continue
            if not text:
                continue
            records.append(
                UserPreference(
                    text=text,
                    id=str(item.get("id") or new_id()),
                    created_at=created_at,
                )
            )
        records.sort(key=lambda entry: entry.created_at)
        return records[-MAX_PREFERENCES:], True

    def _write(self, records: list[UserPreference]) -> None:
        """把偏好列表原子写入 JSON 文件，完成后返回空。"""
        payload = {
            "version": 1,
            "preferences": [
                {
                    "id": item.id,
                    "text": item.text,
                    "created_at": item.created_at.isoformat(),
                }
                for item in records
            ],
        }
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, self._path)

    def _backup_broken(self) -> None:
        """把损坏的偏好文件改名留档，避免下次写入覆盖原内容。"""
        try:
            self._path.replace(self._path.with_name(self._path.name + ".broken"))
        except OSError:
            return
