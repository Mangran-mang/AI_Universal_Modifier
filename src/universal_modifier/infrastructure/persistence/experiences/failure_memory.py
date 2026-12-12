"""用 JSONL 保存失败尝试，供下次遇到同类游戏时参考。"""

import json
import threading
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.failure_memory import FailureCause, FailureRecord

_FILE_LOCK = threading.Lock()
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_SEARCH_RECORDS = 1000
MAX_SUMMARY_LENGTH = 300


class JsonlFailureMemoryRepository:
    """以追加式 JSONL 保存失败记录，并支持按游戏和引擎检索。"""

    def __init__(self, data_directory: Path) -> None:
        """确定失败记录文件路径并创建目录，初始化后返回空。"""
        data_directory.mkdir(parents=True, exist_ok=True)
        self._path = data_directory / "失败经验.jsonl"

    def save(self, record: FailureRecord) -> None:
        """追加一条失败记录，重复内容会被跳过。"""
        with _FILE_LOCK:
            if not record.trial_key and self._is_duplicate(record):
                return
            self._rotate_if_needed()
            try:
                with self._path.open("a", encoding="utf-8") as file:
                    file.write(
                        json.dumps(self._record_to_dict(record), ensure_ascii=False)
                        + "\n"
                    )
            except OSError:
                return

    def search(
        self,
        game_key: str,
        engine: str = "",
        limit: int = 5,
    ) -> list[FailureRecord]:
        """检索同款游戏和同引擎的失败记录，返回列表。"""
        with _FILE_LOCK:
            records = self._load_all()
        same_game = [item for item in records if item.game_key == game_key]
        same_engine: list[FailureRecord] = []
        normalized_engine = engine.strip().casefold()
        if normalized_engine:
            same_engine = [
                item
                for item in records
                if item.game_key != game_key
                and item.engine.strip().casefold() == normalized_engine
            ]
        same_game.sort(key=lambda item: item.created_at, reverse=True)
        same_engine.sort(key=lambda item: item.created_at, reverse=True)
        return (same_game + same_engine)[: max(1, min(limit, 20))]

    def _is_duplicate(self, record: FailureRecord) -> bool:
        """判断是否已有同游戏、同原因、同说明的记录，返回布尔值。"""
        return any(
            item.game_key == record.game_key
            and item.cause is record.cause
            and item.summary == record.summary
            for item in self._load_all()
        )

    def _rotate_if_needed(self) -> None:
        """文件超过上限时改名归档，完成后返回空。"""
        try:
            if self._path.exists() and self._path.stat().st_size > MAX_FILE_BYTES:
                self._path.replace(self._path.with_name(self._path.name + ".1"))
        except OSError:
            return

    def _load_all(self) -> list[FailureRecord]:
        """读取全部有效记录并跳过损坏行，返回记录列表。"""
        if not self._path.exists():
            return []
        try:
            text = self._path.read_text(encoding="utf-8")
        except OSError:
            return []
        records: list[FailureRecord] = []
        for line in text.splitlines()[:MAX_SEARCH_RECORDS]:
            if not line.strip():
                continue
            try:
                records.append(self._dict_to_record(json.loads(line)))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
        return records

    def _record_to_dict(self, record: FailureRecord) -> dict[str, object]:
        """把失败记录转换为 JSONL 字典，返回字段字典。"""
        return {
            "id": record.id,
            "game_key": record.game_key,
            "game_name": record.game_name,
            "engine": record.engine,
            "cause": record.cause.value,
            "summary": record.summary[:MAX_SUMMARY_LENGTH],
            "attempted": list(record.attempted),
            "support_verdict": record.support_verdict,
            "executable_sha256": record.executable_sha256,
            "source": record.source,
            "trial_key": record.trial_key,
            "created_at": record.created_at.isoformat(),
        }

    def _dict_to_record(self, data: dict) -> FailureRecord:
        """把 JSONL 字典转换为失败记录，字段非法时抛出值错误。"""
        attempted = data.get("attempted", [])
        if not isinstance(attempted, list):
            raise ValueError("attempted 字段格式错误")
        return FailureRecord(
            id=str(data["id"]),
            game_key=str(data["game_key"]),
            game_name=str(data["game_name"]),
            engine=str(data.get("engine", "")),
            cause=FailureCause(str(data["cause"])),
            summary=str(data["summary"]),
            attempted=tuple(str(item) for item in attempted),
            support_verdict=str(data.get("support_verdict", "")),
            executable_sha256=str(data.get("executable_sha256", "")),
            source=str(data.get("source", "agent")),
            trial_key=str(data.get("trial_key") or ""),
            created_at=datetime.fromisoformat(str(data["created_at"])),
        )
