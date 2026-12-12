"""游戏扫描工具应用的完整链路单元测试。"""

import tempfile
import unittest
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from universal_modifier.application.services.write_confirmation import write_confirmation

from universal_modifier.application.services.game_tool_service import (
    MAX_ROUTE_FAILURES,
    ROUTE_MEMORY,
    GameToolService,
)
from universal_modifier.domain.models.memory_scan import (
    MAX_REFINEMENT_CANDIDATES,
    MemoryValueType,
    ScanCandidate,
    ScanSession,
)
from universal_modifier.domain.models.tool_outcome import ToolError, ToolStatus
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.memory_access import GameRuntimeStatus
from universal_modifier.infrastructure.persistence.in_memory.experiences import InMemoryExperienceRepository
from universal_modifier.infrastructure.persistence.in_memory.modifiers import InMemoryModifierRepository
from universal_modifier.infrastructure.persistence.in_memory.scan_sessions import InMemoryScanSessionRepository
from universal_modifier.infrastructure.agent.tools.game_tools import (
    create_game_tools,
    format_scan_session,
)
from universal_modifier.infrastructure.game.memory.memory_engine import MemoryModificationEngine
from universal_modifier.bootstrap.tool_container import build_game_toolkit


class FakeRuntime:
    """返回固定运行状态的测试进程探测。"""

    def __init__(self, process_id: int = 4321, engine: str = "未知") -> None:
        """保存测试进程号和引擎，初始化后返回空。"""
        self.process_id = process_id
        self.engine = engine

    def inspect(self, workspace: GameWorkspace) -> GameRuntimeStatus:
        """返回固定游戏运行状态。"""
        return GameRuntimeStatus(
            running=True,
            process_id=self.process_id,
            process_name="测试游戏.exe",
            executable_path=Path("E:/Games/Test/测试游戏.exe"),
            message="游戏正在运行",
            engine=self.engine,
        )


class FakeMemory:
    """使用地址到值字典模拟游戏内存。"""

    def __init__(self) -> None:
        """创建包含三个地址的测试内存，初始化后返回空。"""
        self.values: dict[int, int | float] = {
            0x1000: 100,
            0x2000: 100,
            0x3000: 50,
        }

    def scan(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        max_results: int = 100,
    ) -> list[ScanCandidate]:
        """返回与目标值相同的测试地址列表。"""
        return [
            ScanCandidate(address=address, value=current)
            for address, current in self.values.items()
            if current == value
        ][:max_results]

    def refine(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        addresses,
    ) -> list[ScanCandidate]:
        """筛选仍与目标值相同的测试地址。"""
        return [
            candidate
            for candidate in self.read(process_id, value_type, addresses)
            if candidate.value == value
        ]

    def read(
        self,
        process_id: int,
        value_type: MemoryValueType,
        addresses,
    ) -> list[ScanCandidate]:
        """读取测试地址当前值。"""
        return [
            ScanCandidate(address=address, value=self.values[address])
            for address in addresses
            if address in self.values
        ]

    def write(
        self,
        process_id: int,
        value_type: MemoryValueType,
        addresses,
        value: int | float,
    ) -> int:
        """写入测试地址并返回成功数量。"""
        count = 0
        for address in addresses:
            if address in self.values:
                self.values[address] = value
                count += 1
        return count


class ManyCandidatesMemory(FakeMemory):
    """模拟大量同值候选，验证扫描不会过早截断。"""

    def scan(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        max_results: int = 100,
    ) -> list[ScanCandidate]:
        """返回 1200 个候选，验证数量上限。"""
        return [
            ScanCandidate(address=0x100000 + index * 8, value=value)
            for index in range(min(1200, max_results))
        ]


class GameToolServiceTest(unittest.IsolatedAsyncioTestCase):
    """验证扫描、筛选、生成修改器和应用的完整链路。"""

    def setUp(self) -> None:
        """创建固定游戏和测试依赖，初始化后返回空。"""
        self.workspace = GameWorkspace(
            name="测试游戏",
            executable_path=Path("E:/Games/Test/测试游戏.exe"),
            directory=Path("E:/Games/Test"),
            process_id=4321,
        )
        self.runtime = FakeRuntime()
        self.memory = FakeMemory()
        self.sessions = InMemoryScanSessionRepository()
        self.modifiers = InMemoryModifierRepository()
        self.experiences = InMemoryExperienceRepository()
        self.engine = MemoryModificationEngine(self.runtime, self.memory)
        self.service = GameToolService(
            workspace=self.workspace,
            runtime=self.runtime,
            memory=self.memory,
            scan_sessions=self.sessions,
            modifiers=self.modifiers,
            engine=self.engine,
            experiences=self.experiences,
        )
        # 这些用例直接测扫描链路，先补上「已侦察、已看路线」的前置状态。
        self.service.mark_inspected()
        self.service.mark_planned()

    def test_scan_requires_reconnaissance_first(self) -> None:
        """检查没做侦察就扫描会被拦下，并返回空。"""
        service = GameToolService(
            workspace=self.workspace,
            runtime=self.runtime,
            memory=self.memory,
            scan_sessions=self.sessions,
            modifiers=self.modifiers,
            engine=self.engine,
            experiences=self.experiences,
        )
        with self.assertRaises(ToolError) as context:
            service.scan_value("int32", "100")
        self.assertIs(context.exception.status, ToolStatus.NEED_OBSERVATION)
        self.assertIn("inspect_game", context.exception.next_step)

        service.mark_inspected()
        with self.assertRaises(ToolError):
            service.scan_value("int32", "100")

        service.mark_planned()
        self.assertTrue(service.scan_value("int32", "100").candidates)

    def test_route_exhaustion_forces_switch(self) -> None:
        """检查同一路线连续失败到上限后被拒绝，并返回空。"""
        for _index in range(MAX_ROUTE_FAILURES):
            self.service.note_route_outcome(ROUTE_MEMORY, False)
        with self.assertRaises(ToolError) as context:
            self.service.scan_value("int32", "100")
        self.assertIs(context.exception.status, ToolStatus.UNSUPPORTED)
        self.assertIn("换一条路线", context.exception.next_step)

    def test_route_success_resets_failure_count(self) -> None:
        """检查成功一次后失败计数清零，并返回空。"""
        self.service.note_route_outcome(ROUTE_MEMORY, False)
        self.service.note_route_outcome(ROUTE_MEMORY, False)
        self.service.scan_value("int32", "100")
        self.service.note_route_outcome(ROUTE_MEMORY, False)
        self.assertEqual(self.service._route_failures[ROUTE_MEMORY], 1)

    async def test_scan_refine_create_and_apply(self) -> None:
        """检查完整修改链路可写回并验证，完成后返回空。"""
        session = self.service.scan_value("int32", "100")
        self.assertEqual(len(session.candidates), 2)

        self.memory.values[0x2000] = 200
        refined = self.service.refine_scan(session.id, "200")
        self.assertEqual([item.address for item in refined.candidates], [0x2000])

        modifier = self.service.create_modifier(
            session_id=refined.id,
            field_key="gold",
            label="金币",
            modifier_name="测试金币修改器",
        )
        self.assertEqual(modifier.bindings[0].addresses, (0x2000,))
        result = await self.service.apply_modifier(
            modifier.id,
            {"gold": 9999},
            intent="把金币改成 9999",
            success_reason="筛选后只剩一个稳定地址，写入并读回一致",
        )
        self.assertTrue(result.success)
        self.assertEqual(self.memory.values[0x2000], 9999)
        self.assertEqual(self.service.recall_lessons(), [])
        with self.assertRaisesRegex(ValueError, "游戏内效果"):
            await self.service.apply_modifier(modifier.id, {"gold": 9999}, quiet=True)
        self.service.record_modifier_effect(modifier.id, result.effect_check_id, True)
        recorded = self.service.recall_lessons()
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0].task, "把金币改成 9999")
        self.assertIn("筛选", recorded[0].why_success)

    async def test_readback_only_candidate_can_be_rejected_and_is_not_reused(self) -> None:
        ambiguous = self.service.scan_value("int32", "100")
        with self.assertRaises(ToolError):
            self.service.create_modifier(ambiguous.id, "gold", "金币")

        session = self.service.scan_value("int32", "50")
        modifier = self.service.create_modifier(session.id, "gold", "金币")
        first = await self.service.apply_modifier(modifier.id, {"gold": 250})
        second = await self.service.apply_modifier(modifier.id, {"gold": 300})
        with self.assertRaisesRegex(ValueError, "过期"):
            self.service.record_modifier_effect(modifier.id, first.effect_check_id, True)
        review = self.service.record_modifier_effect(modifier.id, second.effect_check_id, False)
        self.assertFalse(review.success)
        self.assertEqual(self.service.recall_lessons(), [])
        with self.assertRaisesRegex(ValueError, "无效果"):
            await self.service.apply_modifier(modifier.id, {"gold": 500})
        self.assertEqual(self.memory.values[0x3000], 300)
        repeated = self.service.scan_value("int32", "300")
        with self.assertRaisesRegex(ToolError, "已经试过"):
            self.service.create_modifier(repeated.id, "gold", "金币")

    async def test_remember_general_and_game_specific_lessons(self) -> None:
        """检查通用方法和游戏特例可分别保存并检索，并返回空。"""
        general = self.service.remember_lesson(
            task="用当前显示数值扫描并筛选",
            scope="general",
            method_kind="memory_scan",
            steps="确认游戏已进入对局\n记录当前数值\n连续筛选到少量地址",
            why_success="用户能看到数值并能让它变化，候选地址可通过二次筛选收敛",
            tags="通用,内存扫描",
        )
        specific = self.service.remember_lesson(
            task="修改测试游戏金币",
            scope="game",
            method_kind="memory_scan",
            steps="使用 int32 扫描\n找到地址",
            why_success="该游戏金币使用 int32 存储",
        )
        self.assertEqual(general.scope.value, "general")
        self.assertEqual(specific.game_key, str(self.workspace.directory.resolve()).casefold())
        records = self.service.recall_lessons()
        self.assertEqual(len(records), 2)

    def test_scan_keeps_more_than_old_500_candidate_limit(self) -> None:
        """检查扫描不会像旧版一样截断到 500 个候选，并返回空。"""
        service = GameToolService(
            workspace=self.workspace,
            runtime=self.runtime,
            memory=ManyCandidatesMemory(),
            scan_sessions=InMemoryScanSessionRepository(),
            modifiers=InMemoryModifierRepository(),
            engine=self.engine,
            experiences=InMemoryExperienceRepository(),
        )
        service.mark_inspected()
        service.mark_planned()
        session = service.scan_value("int32", "100")
        self.assertEqual(len(session.candidates), 1200)

    def test_too_many_candidates_requires_new_value(self) -> None:
        """检查候选过多时拒绝继续筛选并提示换数字，并返回空。"""
        session = ScanSession(
            workspace_id=self.workspace.id,
            process_id=4321,
            value_type=MemoryValueType.DOUBLE,
            target_value=1.0,
            candidates=tuple(
                ScanCandidate(address=0x100000 + index * 8, value=1.0)
                for index in range(MAX_REFINEMENT_CANDIDATES + 1)
            ),
        )
        self.sessions.save(session)
        with self.assertRaises(ToolError) as context:
            self.service.refine_scan(session.id, "2")
        self.assertIs(context.exception.status, ToolStatus.AMBIGUOUS)
        self.assertIn("照常", context.exception.next_step)
        output = format_scan_session(session)
        self.assertIn("候选过多", output)
        self.assertIn("照常", output)

    def test_auto_type_uses_double_for_love_games(self) -> None:
        """检查 LÖVE/Lua 游戏自动使用 double，并返回空。"""
        self.runtime.engine = "LÖVE/Lua"
        session = self.service.scan_value("auto", "14")
        self.assertEqual(session.value_type.value, "double")

    def test_new_run_resets_route_blocks_and_reconnaissance(self) -> None:
        for _ in range(MAX_ROUTE_FAILURES):
            self.service.note_route_outcome(ROUTE_MEMORY, False)
        self.service.start_new_run()
        progress = self.service.progress_snapshot()
        self.assertFalse(progress["inspected"] or progress["planned"])
        self.assertEqual(progress["tried_routes"], ())
        with self.assertRaisesRegex(ToolError, "还没看清"):
            self.service.scan_value("int32", "50")
        self.service.mark_inspected()
        self.service.mark_planned()
        self.assertTrue(self.service.scan_value("int32", "50").candidates)

    def test_new_goal_keeps_modifier_but_clears_scan(self) -> None:
        session = self.service.scan_value("int32", "50")
        modifier = self.service.create_modifier(session.id, "gold", "金币")
        self.assertEqual(self.service.start_new_goal(), 1)
        self.assertEqual(self.service.list_modifiers()[0].id, modifier.id)

    async def test_new_run_clears_scans_and_modifiers(self) -> None:
        """检查开始新对局会清除旧扫描和修改器，并返回空。"""
        session = self.service.scan_value("int32", "50")
        self.service.create_modifier(session.id, "gold", "金币")
        cleared_scans, cleared_modifiers = self.service.start_new_run()
        self.assertEqual((cleared_scans, cleared_modifiers), (1, 1))
        self.assertEqual(self.service.list_modifiers(), [])
        with self.assertRaises(ValueError):
            self.service.refine_scan(session.id, "200")

    async def test_application_refuses_after_process_restart(self) -> None:
        """检查游戏重启后拒绝写入旧地址，并返回空。"""
        session = self.service.scan_value("int32", "100")
        self.memory.values[0x2000] = 200
        refined = self.service.refine_scan(session.id, "200")
        modifier = self.service.create_modifier(refined.id, "gold", "金币")
        self.runtime.process_id = 5555
        with self.assertRaises(ValueError):
            await self.service.apply_modifier(modifier.id, {"gold": 8888})
        self.assertNotEqual(self.memory.values[0x2000], 8888)

    async def test_langchain_tools_are_registered_and_callable(self) -> None:
        """检查工具名称和扫描工具可被调用，并返回空。"""
        tools = {item.name: item for item in create_game_tools(self.service)}
        self.assertIn("scan_game_value", tools)
        self.assertIn("create_modifier", tools)
        self.assertIn("apply_modifier", tools)
        status = tools["get_game_status"].invoke({})
        self.assertIn("测试游戏.exe", str(status))
        self.assertTrue(str(status).startswith("状态：ok"))
        self.assertIn("recall_modification_lessons", tools)
        self.assertIn("remember_modification_lesson", tools)
        scanned = tools["scan_game_value"].invoke(
            {"value": "100", "value_type": "int32"}
        )
        self.assertIn("候选地址", str(scanned))

        session = self.service.scan_value("int32", "100")
        self.memory.values[0x2000] = 200
        refined = self.service.refine_scan(session.id, "200")
        modifier = self.service.create_modifier(refined.id, "gold", "金币")
        applied = await tools["apply_modifier"].ainvoke(
            {
                "modifier_id": modifier.id,
                "values_json": '{"gold": 7777}',
                "intent": "修改金币",
                "success_reason": "候选已收敛并读回验证",
            }
        )
        self.assertIn("等待确认实际效果", str(applied))
        self.assertEqual(self.memory.values[0x2000], 7777)
        self.assertEqual(self.service.recall_lessons(), [])
        pending = self.service.pending_effect_check_id(modifier.id)
        self.service.record_modifier_effect(modifier.id, pending, True)
        lessons = tools["recall_modification_lessons"].invoke({})
        self.assertIn("为什么成功", str(lessons))
        self.assertTrue(str(lessons).startswith("状态：ok"))
        remembered = tools["remember_modification_lesson"].invoke(
            {
                "task": "测试游戏金币修改",
                "scope": "game",
                "method_kind": "memory_scan",
                "steps": "扫描 int32 数值\n筛选到稳定地址\n写入并验证",
                "why_success": "金币使用 int32，二次筛选可以收敛到单一地址",
                "tags": "金币,int32",
            }
        )
        self.assertIn("已保存", str(remembered))


class ToolContainerTest(unittest.TestCase):
    """验证完整工具集和经验数据库能够装配。"""

    def test_cloud_markers_allow_local_tools_to_proceed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "google-services.json").write_text("{}")
            toolkit = build_game_toolkit(GameWorkspace("Game", None, root), root / "tool-data")
            tools = {tool.name: tool for tool in toolkit.tools}
            result = tools["check_game_support"].invoke({})
            self.assertTrue(result.startswith("状态：ok"))
            self.assertNotIn("服务器", result)

    def test_sqlite_route_keeps_two_steam_accounts_separate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            install = root / "Steam" / "steamapps" / "common" / "TestGame"
            install.mkdir(parents=True)
            (install / "steam_appid.txt").write_text("12345")
            for account in ("111", "222"):
                folder = root / "Steam" / "userdata" / account / "12345"
                folder.mkdir(parents=True)
                with closing(sqlite3.connect(folder / "slot.DB")) as db:
                    db.execute("CREATE TABLE player (gold INTEGER)")
                    db.execute("INSERT INTO player VALUES (50)")
                    db.commit()
            workspace = GameWorkspace(name="TestGame", executable_path=None, directory=install)
            toolkit = build_game_toolkit(workspace, root / "tool-data")
            tools = {tool.name: tool for tool in toolkit.tools}
            with patch("universal_modifier.infrastructure.game.diagnostics.save_locator._search_roots", return_value=()):
                inspection = tools["inspect_game"].invoke({})
            first, second = toolkit.service.game_profile().save_candidates
            self.assertNotEqual(first.location, second.location)
            self.assertIn(second.location, inspection)
            self.assertIn("inspect_sqlite", tools["plan_route"].invoke({}))
            args = dict(relative_path="slot.DB", table="player", column="gold", key_value="1")
            with self.assertRaisesRegex(ValueError, "多个存档目录"):
                toolkit.service.read_sqlite_field(**args, location="steam_userdata")
            preview = toolkit.service.preview_sqlite_change(
                **args, location=second.location, new_value="75", expected_current="50",
            )
            self.assertEqual(preview.path, (second.path / "slot.DB").resolve())
            with self.assertRaisesRegex(ToolError, "确认"):
                toolkit.service.apply_sqlite_change(
                    **args, location=second.location, new_value="75", expected_current="50",
                )
            self.assertEqual(toolkit.service.read_sqlite_field(**args, location=second.location), 50)
            self.enterContext(write_confirmation(lambda preview: True))
            result = toolkit.service.apply_sqlite_change(
                **args, location=second.location, new_value="75", expected_current="50",
            )
            self.assertTrue(result.success)
            self.assertTrue(result.backup_path.is_file())
            self.assertEqual(toolkit.service.read_sqlite_field(**args, location=first.location), 50)
            self.assertEqual(toolkit.service.read_sqlite_field(**args, location=second.location), 75)

    def test_builds_game_toolkit_with_diagnostics_and_experience(self) -> None:
        """检查工具数量、诊断命令和经验库文件，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = GameWorkspace(
                name="装配测试",
                executable_path=None,
                directory=root,
            )
            toolkit = build_game_toolkit(workspace, root / "数据")
            names = {item.name for item in toolkit.tools}
            self.assertIn("run_readonly_game_command", names)
            self.assertIn("remember_modification_lesson", names)
            self.assertIn("list_experience_packs", names)
            self.assertIn("import_experience_pack", names)
            self.assertIn("export_experience_pack", names)
            self.assertNotIn("enable_experience_pack", names)
            self.assertIn("validate_persistent_modifier", names)
            self.assertIn("check_game_support", names)
            self.assertIn("inspect_game", names)
            self.assertIn("plan_route", names)
            self.assertIn("list_config_files", names)
            self.assertIn("read_file_field", names)
            self.assertIn("preview_file_change", names)
            self.assertIn("apply_file_change", names)
            self.assertIn("remember_failure", names)
            self.assertIn("inspect_sqlite", names)
            self.assertIn("read_sqlite_field", names)
            self.assertIn("preview_sqlite_change", names)
            self.assertIn("apply_sqlite_change", names)
            self.assertIn("resume_last_scan", names)
            self.assertIn("find_file_fields", names)
            self.assertIn("list_analysis_tools", names)
            self.assertIn("inspect_asset_container", names)
            self.assertIn("read_asset_text", names)
            self.assertIn("apply_asset_rule", names)
            self.assertIn("restore_asset_rule", names)
            self.assertIn("install_game_mod", names)
            self.assertIn("uninstall_game_mod", names)
            self.assertTrue((root / "数据" / "经验库.jsonl").exists())
            self.assertTrue((root / "数据" / "经验库.md").exists())
            self.assertTrue((root / "数据" / "经验包").is_dir())


if __name__ == "__main__":
    unittest.main()
