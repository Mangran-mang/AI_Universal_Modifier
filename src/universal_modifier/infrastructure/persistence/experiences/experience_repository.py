"""用 JSONL 保存经验，并自动生成 Markdown 阅读版。"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.experience import ExperienceRecord, MethodKind, MethodScope
from universal_modifier.infrastructure.persistence.experiences.verified_lessons import verified_lessons

_FILE_LOCK = threading.Lock()
# 经验库只追加不轮转，而每轮对话都会全量读取一次，
# 超过这个体积后只读末尾，保证注入耗时不随历史增长而变慢。
MAX_LOAD_BYTES = 4 * 1024 * 1024


class JsonlExperienceRepository:
    """以追加式 JSONL 为数据源，并把全部经验渲染成 Markdown。"""

    def __init__(self, data_directory: Path) -> None:
        """设置经验目录和文件路径，初始化后返回空。"""
        self._data_directory = data_directory
        self._jsonl_path = data_directory / "经验库.jsonl"
        self._markdown_path = data_directory / "经验库.md"
        self._data_directory.mkdir(parents=True, exist_ok=True)
        jsonl_existed = self._jsonl_path.exists()
        self._jsonl_path.touch(exist_ok=True)
        if not jsonl_existed or not self._markdown_path.exists():
            with _FILE_LOCK:
                self._render_markdown(self._load_all())

    @classmethod
    def for_game(cls, data_directory: Path, game_directory: Path) -> "JsonlExperienceRepository":
        repository = cls(data_directory)
        with _FILE_LOCK:
            records = repository._load_all()
            existing = {(record.id, record.game_key) for record in records}
            missing = [
                record for record in verified_lessons(game_directory)
                if (record.id, record.game_key) not in existing
            ]
            if missing:
                with repository._jsonl_path.open("a", encoding="utf-8") as file:
                    for record in missing:
                        file.write(json.dumps(repository._record_to_dict(record), ensure_ascii=False) + "\n")
                repository._render_markdown(records + missing)
        return repository

    def save(self, record: ExperienceRecord) -> None:
        """追加一条成功经验并重新生成 Markdown，保存后返回空。"""
        line = json.dumps(self._record_to_dict(record), ensure_ascii=False)
        with _FILE_LOCK:
            with self._jsonl_path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
            self._render_markdown(self._load_all())

    def search(
        self,
        game_key: str,
        query: str = "",
        include_general: bool = True,
        limit: int = 10,
    ) -> list[ExperienceRecord]:
        """检索当前游戏和通用经验，返回按时间倒序的记录列表。"""
        with _FILE_LOCK:
            records = self._load_all()
        candidates = [
            record
            for record in records
            if (record.scope is MethodScope.GENERAL and include_general)
            or record.game_key == game_key
        ]
        normalized = query.strip().casefold()
        if normalized:
            candidates = [
                record
                for record in candidates
                if normalized
                in "\n".join(
                    [
                        record.game_name,
                        record.task,
                        record.why_success,
                        record.evidence,
                        " ".join(record.tags),
                        " ".join(record.steps),
                    ]
                ).casefold()
            ]
        candidates.sort(key=lambda item: (item.scope is MethodScope.GAME, item.created_at), reverse=True)
        return candidates[: max(1, min(limit, 50))]

    def _load_all(self) -> list[ExperienceRecord]:
        """读取全部有效 JSONL 经验，返回经验列表并跳过损坏行。"""
        if not self._jsonl_path.exists():
            return []
        records: list[ExperienceRecord] = []
        for line in self._read_text().splitlines():
            if not line.strip():
                continue
            try:
                records.append(self._dict_to_record(json.loads(line)))
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
        return records

    def _read_text(self) -> str:
        """读取经验文件，超过上限时只读末尾，返回文本内容。"""
        try:
            size = self._jsonl_path.stat().st_size
        except OSError:
            return ""
        if size <= MAX_LOAD_BYTES:
            try:
                return self._jsonl_path.read_text(encoding="utf-8")
            except OSError:
                return ""
        try:
            with self._jsonl_path.open("rb") as file:
                file.seek(size - MAX_LOAD_BYTES)
                # 起点可能落在半行中间，先丢掉这一行再解析。
                file.readline()
                return file.read().decode("utf-8", errors="ignore")
        except OSError:
            return ""

    def _record_to_dict(self, record: ExperienceRecord) -> dict[str, object]:
        """把经验模型转换为可写入 JSONL 的字典，返回字段字典。"""
        return {
            "id": record.id,
            "game_key": record.game_key,
            "game_name": record.game_name,
            "task": record.task,
            "method_kind": record.method_kind.value,
            "scope": record.scope.value,
            "steps": list(record.steps),
            "why_success": record.why_success,
            "tags": list(record.tags),
            "evidence": record.evidence,
            "source": record.source,
            "executable_sha256": record.executable_sha256,
            "modifier_id": record.modifier_id,
            "trial_key": record.trial_key,
            "restart_checks": record.restart_checks,
            "created_at": record.created_at.isoformat(),
        }

    def _dict_to_record(self, data: dict) -> ExperienceRecord:
        """把 JSONL 字典转换为经验模型，返回经验记录。"""
        steps = data["steps"]
        tags = data.get("tags", [])
        if not isinstance(steps, list) or not isinstance(tags, list):
            raise ValueError("经验字段格式错误")
        return ExperienceRecord(
            id=str(data["id"]),
            game_key=str(data["game_key"]),
            game_name=str(data["game_name"]),
            task=str(data["task"]),
            method_kind=MethodKind(str(data["method_kind"])),
            scope=MethodScope(str(data["scope"])),
            steps=tuple(str(item) for item in steps),
            why_success=str(data["why_success"]),
            tags=tuple(str(item) for item in tags),
            evidence=str(data.get("evidence", "")),
            source=str(data.get("source", "agent")),
            executable_sha256=str(data.get("executable_sha256") or ""),
            modifier_id=str(data.get("modifier_id") or ""),
            trial_key=str(data.get("trial_key") or ""),
            restart_checks=max(0, min(2, int(data.get("restart_checks", 0)))),
            created_at=datetime.fromisoformat(str(data["created_at"])),
        )

    def _render_markdown(self, records: list[ExperienceRecord]) -> None:
        """把全部经验渲染成 Markdown 并原子替换，完成后返回空。"""
        general = sorted(
            [item for item in records if item.scope is MethodScope.GENERAL],
            key=lambda item: item.created_at,
            reverse=True,
        )
        specific = sorted(
            [item for item in records if item.scope is MethodScope.GAME],
            key=lambda item: item.created_at,
            reverse=True,
        )
        lines = [
            "# 游戏修改成功经验",
            "",
            "> 本文件由程序自动生成，请勿手动编辑；可靠数据源为同目录的 `经验库.jsonl`。",
            "> 经验库超过 4 MB 后，这里只展示最近的部分记录。",
            "",
            "## 通用方法",
            "",
        ]
        lines.extend(self._render_section(general))
        lines.extend(["", "## 游戏特例", ""])
        lines.extend(self._render_section(specific))
        content = "\n".join(lines).rstrip() + "\n"
        temporary_path = self._markdown_path.with_suffix(".md.tmp")
        temporary_path.write_text(content, encoding="utf-8")
        os.replace(temporary_path, self._markdown_path)

    def _render_section(self, records: list[ExperienceRecord]) -> list[str]:
        """渲染一组经验条目，返回 Markdown 文本行列表。"""
        if not records:
            return ["暂无记录。"]
        lines: list[str] = []
        for record in records:
            title = record.task.replace("\n", " ").strip()
            source = {"auto": "自动记录", "verified": "项目实测"}.get(record.source, "AI 总结")
            heading = f"### {title}" if record.scope is MethodScope.GENERAL else (
                f"### {record.game_name} · {title}"
            )
            lines.extend(
                [
                    heading,
                    "",
                    f"- 方法类型：`{record.method_kind.value}`",
                    f"- 为什么成功：{record.why_success}",
                    f"- 标签：{'、'.join(record.tags) or '无'}",
                    f"- 来源：{source}",
                    f"- 时间：{record.created_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}",
                    "- 步骤：",
                ]
            )
            lines.extend(
                f"  {index}. {step}" for index, step in enumerate(record.steps, start=1)
            )
            if record.evidence:
                lines.append(f"- 验证记录：{record.evidence}")
            lines.append("")
        return lines
