"""持久化修改器存档、跨进程定位和重启验证测试。"""

import tempfile
import unittest
import json
from pathlib import Path
from types import SimpleNamespace

from langchain_core.messages import AIMessage

from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.application.services.modification_mode import modification_mode
from universal_modifier.domain.models.task_state import TurnContext
from universal_modifier.infrastructure.agent.runtime.game_agent import GameAgentSession
from universal_modifier.infrastructure.agent.tools.game_tools import create_game_tools
from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings
from universal_modifier.domain.models.locator import (
    AobLocator,
    LocatorCandidate,
    ModuleOffsetLocator,
    PointerChainLocator,
    format_aob_pattern,
    locator_from_dict,
    locator_to_dict,
    parse_aob_pattern,
)
from universal_modifier.domain.models.memory_scan import MemoryValueType, ScanCandidate
from universal_modifier.domain.models.modifier import ModifierDefinition, PersistenceStatus
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.memory_access import GameRuntimeStatus
from universal_modifier.infrastructure.persistence.in_memory.experiences import InMemoryExperienceRepository
from universal_modifier.infrastructure.persistence.in_memory.scan_sessions import InMemoryScanSessionRepository
from universal_modifier.infrastructure.persistence.modifiers.json_modifier_repository import (
    JsonModifierRepository,
)
from universal_modifier.infrastructure.game.memory.memory_engine import MemoryModificationEngine


class FakeRuntime:
    """返回可切换进程身份且带游戏指纹的测试运行时。"""

    def __init__(self, root: Path) -> None:
        """设置初始进程身份，初始化后返回空。"""
        self.executable = root / "Game.exe"
        self.process_id = 4321
        self.created_at = 1000.0
        self.sha256 = "a" * 64

    def restart(self, process_id: int, created_at: float, sha256: str | None = None) -> None:
        """切换到新的游戏启动实例，完成后返回空。"""
        self.process_id = process_id
        self.created_at = created_at
        if sha256 is not None:
            self.sha256 = sha256

    def inspect(self, workspace: GameWorkspace) -> GameRuntimeStatus:
        """返回当前模拟进程身份。"""
        return GameRuntimeStatus(
            running=True,
            process_id=self.process_id,
            process_name="Game.exe",
            executable_path=self.executable,
            message="游戏正在运行",
            engine="测试",
            process_created_at=self.created_at,
            architecture="x64",
            executable_sha256=self.sha256,
        )


class FakeMemory:
    """用地址到值的字典模拟游戏内存。"""

    def __init__(self) -> None:
        """创建包含目标值的测试内存，初始化后返回空。"""
        self.values: dict[int, int | float] = {0x2000: 100}

    def scan(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        max_results: int = 100,
    ) -> list[ScanCandidate]:
        """返回与目标值相同的测试地址。"""
        return [
            ScanCandidate(address=address, value=current)
            for address, current in self.values.items()
            if current == value
        ][:max_results]

    def refine(self, process_id, value_type, value, addresses):
        """筛选仍与目标值相同的测试地址。"""
        return [
            item
            for item in self.read(process_id, value_type, addresses)
            if item.value == value
        ]

    def read(self, process_id, value_type, addresses):
        """读取测试地址当前值。"""
        return [
            ScanCandidate(address=address, value=self.values[address])
            for address in addresses
            if address in self.values
        ]

    def write(self, process_id, value_type, addresses, value):
        """写入测试地址并返回成功数量。"""
        count = 0
        for address in addresses:
            if address in self.values:
                self.values[address] = value
                count += 1
        return count


class FakeLocators:
    """把原地址映射到新进程地址的测试定位器。"""

    def __init__(self, mapping: dict[int, int] | None = None) -> None:
        """保存地址映射，初始化后返回空。"""
        self.mapping = mapping or {}

    def build_locators(self, process_id, address, memory_type):
        """为测试地址生成模块偏移候选。"""
        return (ModuleOffsetLocator(module_name="Game.exe", offset=address),)

    def resolve(self, process_id, locator):
        """按定位器中的原地址返回当前进程地址。"""
        if isinstance(locator, ModuleOffsetLocator):
            return self.mapping.get(locator.offset, locator.offset)
        raise ValueError("测试定位器类型不支持")


class PersistentModifierFlowTest(unittest.IsolatedAsyncioTestCase):
    """验证保存、恢复、重启验证和拒绝旧地址的完整链路。"""

    def setUp(self) -> None:
        """创建临时存档、服务和模拟进程，初始化后返回空。"""
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.workspace = GameWorkspace(
            name="测试游戏",
            executable_path=self.root / "Game.exe",
            directory=self.root,
            process_id=4321,
        )
        self.runtime = FakeRuntime(self.root)
        self.memory = FakeMemory()
        self.locators = FakeLocators()
        self.registry = JsonModifierRepository(self.root / "修改器", self.workspace)
        self.service = self.make_service()

    def tearDown(self) -> None:
        """清理临时目录，完成后返回空。"""
        self.temporary.cleanup()

    def make_service(self) -> GameToolService:
        """使用当前模拟依赖装配修改器服务，返回服务对象。"""
        engine = MemoryModificationEngine(self.runtime, self.memory, self.locators)
        service = GameToolService(
            workspace=self.workspace,
            runtime=self.runtime,
            memory=self.memory,
            scan_sessions=InMemoryScanSessionRepository(),
            modifiers=self.registry,
            engine=engine,
            experiences=InMemoryExperienceRepository(),
            locators=self.locators,
        )
        # 用例直接测扫描链路，先补上「已侦察、已看路线」的前置状态。
        service.mark_inspected()
        service.mark_planned()
        return service

    def create_candidate(self):
        """扫描并生成一个带定位规则的修改器，返回修改器定义。"""
        session = self.service.scan_value("int32", "100")
        return self.service.create_modifier(session.id, "gold", "金币")

    async def test_agent_cannot_fall_back_to_temporary_or_apply_an_old_one(self):
        self.locators.build_locators = lambda *_: ()
        scan = self.service.scan_value("int32", "100")
        tools = create_game_tools(self.service)
        by_name = {tool.name: tool for tool in tools}
        args = dict(session_id=scan.id, field_key="gold", label="金币")
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])

        class Agent:
            async def ainvoke(self, payload, config):
                result = await by_name["create_modifier"].ainvoke(args, config=config)
                return {"messages": [AIMessage(content=result)]}

        toolkit = SimpleNamespace(service=self.service, tools=tools)
        session = GameAgentSession(toolkit, agent_builder=lambda *_: Agent())
        first = await session.send("做成持久修改器", settings, "test", turn_context=TurnContext("persistent"))
        self.assertIn("no_persistent_rule", first.reply)
        self.assertIn("未生成临时修改器", first.reply)
        self.assertIsNone(first.modifier)
        self.assertEqual(self.service.list_modifiers(), [])
        followup = await session.send("继续", settings, "test")
        self.assertIsNone(followup.modifier)
        self.assertEqual(self.service.list_modifiers(), [])
        single = await session.send("只改这一次", settings, "test", turn_context=TurnContext("single"))
        self.assertIs(single.modifier.persistence_status, PersistenceStatus.TEMPORARY)
        with modification_mode("persistent"):
            result = await by_name["apply_modifier"].ainvoke(dict(
                modifier_id=single.modifier.id, values_json='{"gold": 999}',
                intent="single", success_reason="",
            ))
        self.assertIn("未写入", result)
        self.assertEqual(self.memory.values[0x2000], 100)

    async def test_agent_returns_saved_rule_and_refreshes_after_validation(self):
        scan = self.service.scan_value("int32", "100")
        tools = create_game_tools(self.service)
        by_name = {tool.name: tool for tool in tools}
        settings = ModelSettings.from_preset(MODEL_PRESETS[0])
        toolkit = SimpleNamespace(service=self.service, tools=tools)

        class Agent:
            async def ainvoke(self, payload, config):
                saved = toolkit.service.list_modifiers()
                if saved:
                    result = await by_name["validate_persistent_modifier"].ainvoke(dict(
                        modifier_id=saved[0].id, current_values_json='{"gold": 100}',
                    ), config=config)
                else:
                    result = await by_name["create_modifier"].ainvoke(dict(
                        session_id=scan.id, field_key="gold", label="金币",
                    ), config=config)
                return {"messages": [AIMessage(content=result)]}

        session = GameAgentSession(toolkit, agent_builder=lambda *_: Agent())
        first = await session.send("做成持久修改器", settings, "test", turn_context=TurnContext("persistent"))
        self.assertIs(first.modifier.persistence_status, PersistenceStatus.CANDIDATE)
        self.assertIn("重启后验证并恢复", first.reply)
        for i in (1, 2):
            self.runtime.restart(5000 + i, 2000.0 + i)
            result = await session.send("重启了，现在是100", settings, "test")
            self.assertEqual(result.modifier.id, first.modifier.id)
            self.assertEqual(result.modifier.validation_runs, i)
        self.assertIn("持久可用", result.reply)

    def test_missing_identity_rejects_persistent_save_and_mode_is_scoped(self):
        self.runtime.sha256 = ""
        with modification_mode("persistent"), self.assertRaisesRegex(ValueError, "启动身份"):
            self.create_candidate()
        self.assertEqual(self.service.list_modifiers(), [])
        self.assertIs(self.create_candidate().persistence_status, PersistenceStatus.TEMPORARY)

    async def test_candidate_is_saved_and_can_be_validated_twice(self) -> None:
        """检查候选跨进程不直接写入、两次独立进程后变为持久可用。"""
        with modification_mode("persistent"):
            modifier = self.create_candidate()
        self.assertIs(modifier.persistence_status, PersistenceStatus.CANDIDATE)
        reopened = JsonModifierRepository(self.root / "修改器", self.workspace)
        loaded = reopened.get(modifier.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.bindings[0].candidates[0].address, 0x2000)

        self.runtime.restart(5001, 2000.0)
        self.memory.values = {0x9000: 100}
        self.locators.mapping = {0x2000: 0x9000}
        with self.assertRaises(ValueError):
            await self.service.apply_modifier(modifier.id, {"gold": 999})

        first = await self.service.validate_persistent_modifier(
            modifier.id,
            {"gold": 100},
        )
        self.assertIs(first.modifier.persistence_status, PersistenceStatus.VERIFYING)
        self.assertEqual(first.modifier.validation_runs, 1)
        self.assertEqual(first.modifier.bindings[0].addresses, (0x9000,))

        self.runtime.restart(5002, 3000.0)
        self.memory.values = {0xA000: 100}
        self.locators.mapping = {0x2000: 0xA000}
        second = await self.service.validate_persistent_modifier(
            modifier.id,
            {"gold": 100},
        )
        self.assertIs(second.modifier.persistence_status, PersistenceStatus.STABLE)
        self.assertEqual(second.modifier.validation_runs, 2)

        applied = await self.service.apply_modifier(modifier.id, {"gold": 777})
        self.assertTrue(applied.success)
        self.assertEqual(self.memory.values[0xA000], 777)

    async def test_same_process_survives_application_restart(self) -> None:
        """检查应用重开但游戏进程未变时可直接恢复写入。"""
        modifier = self.create_candidate()
        reopened_registry = JsonModifierRepository(self.root / "修改器", self.workspace)
        engine = MemoryModificationEngine(self.runtime, self.memory, self.locators)
        reopened_service = GameToolService(
            workspace=self.workspace,
            runtime=self.runtime,
            memory=self.memory,
            scan_sessions=InMemoryScanSessionRepository(),
            modifiers=reopened_registry,
            engine=engine,
            experiences=InMemoryExperienceRepository(),
            locators=self.locators,
        )
        applied = await reopened_service.apply_modifier(modifier.id, {"gold": 4321})
        self.assertTrue(applied.success)
        self.assertEqual(self.memory.values[0x2000], 4321)

    async def test_new_run_keeps_rules_but_clears_runtime_addresses(self) -> None:
        """检查新对局保留持久规则、清空旧地址并拒绝直接写入。"""
        modifier = self.create_candidate()
        self.runtime.restart(6001, 2100.0)
        self.memory.values = {0x9000: 100}
        self.locators.mapping = {0x2000: 0x9000}
        await self.service.validate_persistent_modifier(modifier.id, {"gold": 100})

        self.service.start_new_run()
        retained = self.registry.get(modifier.id)
        self.assertIsNotNone(retained)
        self.assertEqual(retained.bindings[0].addresses, ())
        with self.assertRaises(ValueError):
            await self.service.apply_modifier(modifier.id, {"gold": 555})
        self.assertEqual(self.memory.values[0x9000], 100)

    async def test_same_pid_with_new_creation_time_never_uses_old_address(self) -> None:
        """检查 PID 复用但创建时间变化时不会回退写旧地址。"""
        modifier = self.create_candidate()
        definition = ModifierDefinition(
            workspace_id=modifier.workspace_id,
            name=modifier.name,
            fields=modifier.fields,
            bindings=modifier.bindings,
            process_id=modifier.process_id,
            process_created_at=1000.0,
            executable_path=str(self.runtime.executable),
            executable_sha256=self.runtime.sha256,
            persistence_status=PersistenceStatus.TEMPORARY,
        )
        self.registry.save(definition)
        self.runtime.created_at = 1001.0
        self.memory.values[0x2000] = 100
        with self.assertRaises(ValueError):
            await self.service.apply_modifier(definition.id, {"gold": 888})
        self.assertEqual(self.memory.values[0x2000], 100)

    async def test_game_update_rejects_old_rules(self) -> None:
        """检查游戏指纹变化时验证和写入都被拒绝。"""
        modifier = self.create_candidate()
        self.runtime.sha256 = "b" * 64
        with self.assertRaises(ValueError):
            await self.service.apply_modifier(modifier.id, {"gold": 888})
        with self.assertRaises(ValueError):
            await self.service.validate_persistent_modifier(
                modifier.id,
                {"gold": 100},
            )

    async def test_value_mismatch_does_not_mark_success(self) -> None:
        """检查当前值与定位结果不一致时拒绝验证。"""
        modifier = self.create_candidate()
        values = {0x9000: 123}
        self.runtime.restart(7001, 2500.0)
        self.memory.values = values
        self.locators.mapping = {0x2000: 0x9000}
        with self.assertRaises(ValueError):
            await self.service.validate_persistent_modifier(
                modifier.id,
                {"gold": 100},
            )
        unchanged = self.registry.get(modifier.id)
        self.assertEqual(unchanged.validation_runs, 0)

    async def test_same_process_validation_is_not_counted_twice(self) -> None:
        """检查同一进程重复验证只刷新地址，不增加重启次数。"""
        modifier = self.create_candidate()
        first = await self.service.validate_persistent_modifier(
            modifier.id,
            {"金币": "100"},
        )
        self.assertIs(first.modifier.persistence_status, PersistenceStatus.CANDIDATE)
        second = await self.service.validate_persistent_modifier(
            modifier.id,
            {"gold": 100},
        )
        self.assertEqual(second.modifier.validation_runs, 0)


class ModifierPersistenceSafetyTest(unittest.IsolatedAsyncioTestCase):
    """验证进程身份和游戏版本不匹配时不能写入。"""

    def test_runtime_identity_requires_creation_time_and_hash(self) -> None:
        """检查仅 PID 相同不会被判断为同一启动实例。"""
        root = Path("E:/Games/Test")
        runtime = FakeRuntime(root)
        status = runtime.inspect(
            GameWorkspace(name="测试", executable_path=root / "Game.exe", directory=root)
        )
        definition = ModifierDefinition(
            workspace_id="workspace",
            name="测试",
            fields=(),
            bindings=(),
            process_id=4321,
            process_created_at=999.0,
            executable_path=str(root / "Game.exe"),
            executable_sha256="a" * 64,
        )
        from universal_modifier.infrastructure.game.memory.memory_engine import runtime_matches_modifier

        self.assertFalse(runtime_matches_modifier(status, definition))

    def test_corrupt_file_is_not_silently_overwritten(self) -> None:
        """检查损坏的存档读取为空且写入被拒绝，原文件保持不变。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = GameWorkspace(
                name="损坏测试",
                executable_path=root / "Game.exe",
                directory=root,
            )
            repository = JsonModifierRepository(root / "修改器", workspace)
            repository.path.write_text("{损坏内容", encoding="utf-8")
            self.assertEqual(repository.list_for_workspace(workspace.id), [])
            definition = ModifierDefinition(
                workspace_id=workspace.id,
                name="测试修改器",
                fields=(),
            )
            with self.assertRaises(RuntimeError):
                repository.save(definition)
            self.assertEqual(
                repository.path.read_text(encoding="utf-8"),
                "{损坏内容",
            )

    def test_single_broken_entry_is_skipped(self) -> None:
        """检查单条损坏记录被跳过，其他合法记录仍能恢复。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = GameWorkspace(
                name="跳过测试",
                executable_path=root / "Game.exe",
                directory=root,
            )
            repository = JsonModifierRepository(root / "修改器", workspace)
            definition = ModifierDefinition(
                workspace_id=workspace.id,
                name="正常修改器",
                fields=(),
            )
            repository.save(definition)
            document = json.loads(repository.path.read_text(encoding="utf-8"))
            document["modifiers"].append({"id": "broken", "workspace_id": workspace.id})
            repository.path.write_text(
                json.dumps(document, ensure_ascii=False),
                encoding="utf-8",
            )
            restored = repository.list_for_workspace(workspace.id)
            self.assertEqual([item.id for item in restored], [definition.id])


class LocatorModelTest(unittest.TestCase):
    """验证定位器序列化和 AOB 文本边界。"""

    def test_round_trip_supported_locators(self) -> None:
        """检查模块、AOB 和指针链可以安全序列化恢复。"""
        locators = (
            ModuleOffsetLocator(module_name="Game.exe", offset=0x1234),
            AobLocator(pattern="48 8B ?? 10", offset_to_target=-8),
            PointerChainLocator(
                module_name="Game.exe",
                static_offset=0x100,
                offsets=(0x10, -0x8, 0x20),
                pointer_size=8,
            ),
        )
        for locator in locators:
            self.assertEqual(locator_from_dict(locator_to_dict(locator)), locator)

    def test_rejects_bad_aob_and_module_names(self) -> None:
        """检查全通配特征码和路径式模块名被拒绝。"""
        with self.assertRaises(ValueError):
            parse_aob_pattern("?? ?? ??")
        with self.assertRaises(ValueError):
            locator_to_dict(ModuleOffsetLocator(module_name="../Game.exe", offset=1))
        with self.assertRaises(ValueError):
            locator_from_dict({"kind": "pointer_chain", "module_name": "Game.exe", "static_offset": 1, "offsets": [1, 2, 3, 4], "pointer_size": 8})

    def test_formats_aob_with_wildcards(self) -> None:
        """检查通配符格式化保留问号并大写字节。"""
        pattern = (0x48, None, 0x8B)
        self.assertEqual(format_aob_pattern(pattern), "48 ?? 8B")


if __name__ == "__main__":
    unittest.main()
