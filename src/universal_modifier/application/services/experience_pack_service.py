"""经验包导出、扫描、启用和社区经验检索服务。"""

import re
from pathlib import Path

from universal_modifier.domain.models.experience import ExperienceRecord, MethodScope
from universal_modifier.domain.models.experience_pack import (
    ExperiencePack,
    ExperiencePackSummary,
    SharedLesson,
    StoredExperiencePack,
)
from universal_modifier.domain.models.game_identity import GameIdentity
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.experience import ExperienceRepository
from universal_modifier.domain.ports.experience_pack import ExperiencePackStore
from universal_modifier.domain.ports.game_identity import GameIdentityProvider

WINDOWS_PATH_PATTERN = re.compile(r"[A-Za-z]:\\[^\s，。；;]+")
HEX_ADDRESS_PATTERN = re.compile(r"\b0x[0-9A-Fa-f]{4,}\b")
PROCESS_ID_PATTERN = re.compile(r"(?i)\bPID[：:\s]*\d+")


class ExperiencePackService:
    """管理当前游戏的经验包，并把已启用经验提供给 AI。"""

    def __init__(
        self,
        workspace: GameWorkspace,
        identity_provider: GameIdentityProvider,
        store: ExperiencePackStore,
        local_experiences: ExperienceRepository,
    ) -> None:
        """注入游戏、游戏身份、经验包和本地经验依赖，初始化后返回空。"""
        self._workspace = workspace
        self._identity_provider = identity_provider
        self._store = store
        self._local_experiences = local_experiences
        self._identity: GameIdentity | None = None

    def game_identity(self) -> GameIdentity:
        """读取或缓存当前游戏的可移植身份，返回游戏身份。"""
        if self._identity is None:
            self._identity = self._identity_provider.inspect(self._workspace)
        return self._identity

    def export_pack(self, author: str, pack_name: str = "") -> Path:
        """把当前游戏经验脱敏导出为经验包，返回主文件路径。"""
        normalized_author = author.strip()
        if not normalized_author:
            raise ValueError("请填写经验包作者名称")
        if len(normalized_author) > 40:
            raise ValueError("作者名称不能超过 40 个字符")
        local_records = self._local_experiences.search(
            game_key=self._game_key(),
            query="",
            include_general=False,
            limit=50,
        )
        lessons = tuple(
            self._to_shared_lesson(record)
            for record in local_records
            if record.scope is MethodScope.GAME
        )
        if not lessons:
            raise ValueError("当前游戏还没有可分享的成功经验，请先完成一次修改并让 AI 总结方法")
        identity = self.game_identity()
        pack = ExperiencePack(
            game=identity,
            author=normalized_author,
            name=pack_name.strip() or f"{self._workspace.name}修改经验",
            lessons=lessons,
        )
        return self._store.save(pack)

    def local_lessons(self) -> list[ExperienceRecord]:
        """读取当前游戏和跨游戏经验，供桌面经验库展示。"""
        return self._local_experiences.search(self._game_key(), limit=50)

    def import_pack(self, source_path: str | Path) -> Path:
        """导入与当前游戏匹配的外部经验包，返回归档后的文件路径。"""
        return self._store.import_pack_file(
            Path(source_path),
            self.game_identity(),
        )

    def pack_directory(self) -> Path:
        """返回当前游戏的经验包目录，返回绝对路径。"""
        return self._store.game_directory(self.game_identity())

    def list_packs(self) -> list[ExperiencePackSummary]:
        """扫描当前游戏经验包，返回经验包摘要列表。"""
        return [
            ExperiencePackSummary(
                pack_id=stored.pack.pack_id,
                name=stored.pack.name,
                author=stored.pack.author,
                game_name=stored.pack.game.name,
                lesson_count=len(stored.pack.lessons),
                enabled=stored.enabled,
                file_name=stored.file_path.name,
            )
            for stored in self._stored_packs()
        ]

    def set_enabled(self, pack_id: str, enabled: bool) -> None:
        """启用或停用指定经验包，完成后返回空。"""
        stored = next(
            (item for item in self._stored_packs() if item.pack.pack_id == pack_id),
            None,
        )
        if stored is None:
            raise ValueError("找不到这个经验包，或经验包校验失败")
        self._store.set_enabled(pack_id, stored.pack.checksum, enabled)

    def enabled_lessons(self, query: str = "", limit: int = 12) -> list[ExperienceRecord]:
        """把已启用社区经验转换为检索记录，返回经验列表。"""
        records: list[ExperienceRecord] = []
        for stored in self._stored_packs():
            if not stored.enabled:
                continue
            for lesson in stored.pack.lessons:
                records.append(
                    ExperienceRecord(
                        game_key=self._game_key(),
                        game_name=self._workspace.name,
                        task=lesson.task,
                        method_kind=lesson.method_kind,
                        scope=MethodScope.GAME,
                        steps=lesson.steps,
                        why_success=lesson.why_success,
                        tags=lesson.tags,
                        evidence=(
                            f"社区经验包《{stored.pack.name}》，"
                            f"作者 {stored.pack.author}"
                        ),
                        source=f"community:{stored.pack.author}",
                        created_at=lesson.created_at,
                    )
                )
        normalized_query = query.strip().casefold()
        if normalized_query:
            records = [
                record
                for record in records
                if normalized_query
                in "\n".join(
                    [
                        record.task,
                        record.why_success,
                        " ".join(record.steps),
                        " ".join(record.tags),
                    ]
                ).casefold()
            ]
        records.sort(key=lambda record: record.created_at, reverse=True)
        return records[: max(1, min(limit, 30))]

    def _stored_packs(self) -> list[StoredExperiencePack]:
        """读取当前游戏全部有效经验包，返回存储经验包列表。"""
        return self._store.list_for_game(self.game_identity())

    def _to_shared_lesson(self, record: ExperienceRecord) -> SharedLesson:
        """把本地经验脱敏为共享经验，返回共享经验对象。"""
        steps = tuple(
            sanitized
            for text in record.steps
            if (sanitized := self._sanitize(text))
        )
        why_success = self._sanitize(record.why_success)
        task = self._sanitize(record.task)
        tags = tuple(
            sanitized
            for tag in record.tags
            if (sanitized := self._sanitize(tag))
        )
        if not task or not why_success or not steps:
            raise ValueError("存在无法脱敏的经验记录，已停止导出")
        return SharedLesson(
            task=task,
            method_kind=record.method_kind,
            steps=steps,
            why_success=why_success,
            tags=tags,
            source=record.source,
            created_at=record.created_at,
        )

    def _sanitize(self, value: str) -> str:
        """移除本机路径、内存地址和进程号，返回脱敏文本。"""
        sanitized = WINDOWS_PATH_PATTERN.sub("[本机路径]", value)
        sanitized = HEX_ADDRESS_PATTERN.sub("[内存地址]", sanitized)
        sanitized = PROCESS_ID_PATTERN.sub("PID [已隐藏]", sanitized)
        return sanitized.strip()

    def _game_key(self) -> str:
        """生成当前游戏的本地经验键，返回路径字符串。"""
        return str(self._workspace.directory.resolve()).casefold()
