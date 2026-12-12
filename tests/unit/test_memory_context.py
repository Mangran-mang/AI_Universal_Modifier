"""每轮自动带出历史记录的单元测试。"""

from dataclasses import replace
from types import SimpleNamespace
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.domain.models.experience import (
    ExperienceRecord,
    MethodKind,
    MethodScope,
)
from universal_modifier.domain.models.failure_memory import FailureCause, FailureRecord
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.persistence.experiences.failure_memory import (
    JsonlFailureMemoryRepository,
)
from universal_modifier.infrastructure.persistence.in_memory.experiences import (
    InMemoryExperienceRepository,
)
from universal_modifier.infrastructure.persistence.in_memory.modifiers import (
    InMemoryModifierRepository,
)
from universal_modifier.infrastructure.persistence.in_memory.scan_sessions import (
    InMemoryScanSessionRepository,
)
from universal_modifier.infrastructure.persistence.preferences.json_user_preference import (
    JsonUserPreferenceRepository,
)


class MemoryContextTest(unittest.TestCase):
    """验证偏好、经验和失败记录会按本轮目标带出。"""

    def setUp(self) -> None:
        """创建临时数据目录和最小依赖，初始化后返回空。"""
        self._directory = tempfile.TemporaryDirectory()
        root = Path(self._directory.name)
        self.workspace = GameWorkspace(
            name="小丑牌",
            executable_path=Path("E:/Games/Balatro/Balatro.exe"),
            directory=Path("E:/Games/Balatro"),
            process_id=None,
        )
        self.experiences = InMemoryExperienceRepository()
        self.failures = JsonlFailureMemoryRepository(root)
        self.preferences = JsonUserPreferenceRepository(root)
        self.service = GameToolService(
            workspace=self.workspace,
            runtime=None,
            memory=None,
            scan_sessions=InMemoryScanSessionRepository(),
            modifiers=InMemoryModifierRepository(),
            engine=None,
            experiences=self.experiences,
            failures=self.failures,
            preferences=self.preferences,
        )

    def tearDown(self) -> None:
        """清理临时目录。"""
        self._directory.cleanup()

    def _lesson(
        self,
        task: str,
        tags: tuple[str, ...],
        minutes: int = 0,
    ) -> ExperienceRecord:
        """构造一条当前游戏的测试经验。"""
        return ExperienceRecord(
            game_key=str(self.workspace.directory.resolve()).casefold(),
            game_name="小丑牌",
            task=task,
            method_kind=MethodKind.MEMORY_SCAN,
            scope=MethodScope.GAME,
            steps=("用画面数值扫描", "在游戏内改变一次数值再筛选"),
            why_success="两次采样能把候选收敛到唯一地址",
            tags=tags,
            created_at=datetime.now(UTC) - timedelta(minutes=minutes),
        )

    def test_empty_when_nothing_is_stored(self) -> None:
        """检查没有任何记录时返回空字符串，不产生额外提示。"""
        self.assertEqual(self.service.build_memory_context("改金币"), "")

    def test_verified_matches_rank_first_and_old_versions_are_filtered(self) -> None:
        self.service._identity = SimpleNamespace(
            inspect=lambda _: SimpleNamespace(executable_sha256="current", engine="test")
        )
        lesson = self._lesson("金币", ("金币",))
        old = replace(lesson, executable_sha256="old", task="金币旧版")
        checked = replace(lesson, executable_sha256="current", source="user_confirmed",
                          task="金币实测", trial_key="gold")
        for item in (lesson, old, checked):
            self.experiences.save(item)
        records = self.service.recall_lessons()
        self.assertEqual([r.task for r in records], ["金币实测", "金币"])
        for _ in range(2):
            self.failures.save(FailureRecord(
                game_key=lesson.game_key, game_name="小丑牌", engine="test",
                cause=FailureCause.NO_GAME_EFFECT, summary="金币无效", executable_sha256="current",
                trial_key="gold", source="user_confirmed",
            ))
        self.assertEqual(self.service.recall_lessons()[0].task, "金币")
        self.assertIn("失败 2 次", self.service.build_memory_context("改金币"))

    def test_preferences_are_always_included(self) -> None:
        """检查偏好不依赖关键词，任何输入都会带上。"""
        self.preferences.add("只在单人模式下修改")
        context = self.service.build_memory_context("随便说点什么")
        self.assertIn("玩家的长期偏好", context)
        self.assertIn("只在单人模式下修改", context)

    def test_matching_lesson_is_selected_by_keyword(self) -> None:
        """检查按本轮目标挑出相关经验，忽略无关经验。"""
        self.experiences.save(self._lesson("修改小丑牌局内金钱", ("金钱", "金币"), minutes=10))
        self.experiences.save(self._lesson("修改小丑牌血量", ("血量", "生命"), minutes=5))
        context = self.service.build_memory_context("帮我把金币改成 9999")
        self.assertIn("修改小丑牌局内金钱", context)
        self.assertNotIn("修改小丑牌血量", context)

    def test_no_lessons_when_nothing_matches(self) -> None:
        """检查完全没有关键词命中时不注入任何经验，避免无关方法被照做。"""
        self.experiences.save(self._lesson("修改小丑牌局内金钱", ("金钱", "金币")))
        context = self.service.build_memory_context("你好")
        self.assertNotIn("相关成功经验", context)
        self.assertEqual(context, "")

    def test_step_only_overlap_is_not_treated_as_relevant(self) -> None:
        """检查只在本轮的通用词出现在步骤里时不算命中。"""
        record = ExperienceRecord(
            game_key=str(self.workspace.directory.resolve()).casefold(),
            game_name="小丑牌",
            task="修改血量",
            method_kind=MethodKind.MEMORY_SCAN,
            scope=MethodScope.GAME,
            steps=("先用金币扫描，再筛选候选",),
            why_success="金币和血量都在同一块对象里",
            tags=("血量",),
            created_at=datetime.now(UTC),
        )
        self.experiences.save(record)
        context = self.service.build_memory_context("帮我改金币")
        self.assertNotIn("修改血量", context)

    def test_other_game_failure_without_keywords_is_skipped(self) -> None:
        """检查不同游戏、描述也不相关的失败记录不会被带出。"""
        self.failures.save(
            FailureRecord(
                game_key="other-game-key",
                game_name="别的游戏",
                engine="LÖVE",
                cause=FailureCause.VALUE_NOT_IN_MEMORY,
                summary="存档是加密的二进制文件",
            )
        )
        context = self.service.build_memory_context("帮我改金币")
        self.assertNotIn("已经失败过的做法", context)

    def test_failure_records_are_included(self) -> None:
        """检查失败记录会随上下文带出，提醒不要重复。"""
        self.failures.save(
            FailureRecord(
                game_key=str(self.workspace.directory.resolve()).casefold(),
                game_name="小丑牌",
                engine="LÖVE",
                cause=FailureCause.VALUE_NOT_IN_MEMORY,
                summary="金币在 Lua 堆对象里，普通内存字段写入无效",
            )
        )
        context = self.service.build_memory_context("改金币")
        self.assertIn("已经失败过的做法", context)
        self.assertIn("画面上的数值和内存里的数值对不上", context)

    def test_context_warns_that_records_need_reverification(self) -> None:
        """检查注入内容明确声明历史记录不能当作本轮结果。"""
        self.preferences.add("不要动存档文件")
        context = self.service.build_memory_context("改金币")
        self.assertIn("必须重新验证", context)

    def test_remember_preference_without_store_is_rejected(self) -> None:
        """检查没有偏好存储时给出明确错误，而不是静默丢弃。"""
        service = GameToolService(
            workspace=self.workspace,
            runtime=None,
            memory=None,
            scan_sessions=InMemoryScanSessionRepository(),
            modifiers=InMemoryModifierRepository(),
            engine=None,
            experiences=self.experiences,
        )
        with self.assertRaises(ValueError):
            service.remember_preference("记住这条")


if __name__ == "__main__":
    unittest.main()
