"""游戏适配器注册表与语义定位生成的单元测试。"""

import unittest

from universal_modifier.application.services.game_adapter_registry import (
    GameAdapterRegistry,
)
from universal_modifier.domain.models.game_adapter import (
    AdapterFieldCapability,
    AdapterSupport,
    GameAdapterDescriptor,
)
from universal_modifier.domain.models.locator import LuaTableLocator
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.infrastructure.game.locator.address_locator import (
    WindowsAddressLocator,
)

TEST_DESCRIPTOR = GameAdapterDescriptor(
    adapter_id="test_lua",
    display_name="测试引擎适配器",
    executable_names=("TestGame.exe",),
    fields=(
        AdapterFieldCapability(
            field_key="gold",
            label="金币",
            memory_type=MemoryValueType.DOUBLE,
            path=("save", "gold"),
            aliases=("money",),
        ),
    ),
    verified_fingerprints=("f" * 64,),
)


class FakeAdapter:
    """声明固定能力并按路径返回预设地址的测试适配器。"""

    def __init__(
        self,
        descriptor: GameAdapterDescriptor = TEST_DESCRIPTOR,
        address: int = 0x1234,
    ) -> None:
        """保存声明和目标地址，初始化后返回空。"""
        self._descriptor = descriptor
        self._address = address
        self.locate_calls = 0

    @property
    def descriptor(self) -> GameAdapterDescriptor:
        """返回测试适配器声明。"""
        return self._descriptor

    def support(
        self,
        executable_name: str,
        executable_sha256: str = "",
    ) -> AdapterSupport:
        """按声明的已验证指纹判断支持程度。"""
        if not self._descriptor.matches_executable(executable_name):
            return AdapterSupport.UNSUPPORTED
        if not self._descriptor.verified_fingerprints:
            return AdapterSupport.UNVERIFIED_VERSION
        if executable_sha256.casefold() in {
            item.casefold() for item in self._descriptor.verified_fingerprints
        }:
            return AdapterSupport.SUPPORTED
        return AdapterSupport.UNSUPPORTED

    def locate(self, process_id: int, path: tuple[str, ...]) -> int:
        """返回预设地址并记录调用次数。"""
        self.locate_calls += 1
        return self._address


class GameAdapterRegistryTest(unittest.TestCase):
    """验证注册、版本匹配和语义定位器生成。"""

    def test_finds_adapter_by_executable_name(self) -> None:
        """检查按程序名匹配到适配器并标记已验证版本，并返回空。"""
        registry = GameAdapterRegistry([FakeAdapter()])
        match = registry.find("testgame.exe", "f" * 64)
        self.assertIsNotNone(match)
        self.assertIs(match.support, AdapterSupport.SUPPORTED)
        self.assertTrue(match.usable)
        self.assertIn("已验证", match.reason)

    def test_unverified_version_is_reported_but_usable(self) -> None:
        """检查未声明已验证版本时提示尝试但可继续，并返回空。"""
        descriptor = GameAdapterDescriptor(
            adapter_id="raw",
            display_name="未验证适配器",
            executable_names=("TestGame.exe",),
        )
        registry = GameAdapterRegistry([FakeAdapter(descriptor)])
        match = registry.find("TestGame.exe", "a" * 64)
        self.assertIsNotNone(match)
        self.assertIs(match.support, AdapterSupport.UNVERIFIED_VERSION)
        self.assertTrue(match.usable)
        self.assertIn("还没有在本机验证", match.reason)

    def test_version_mismatch_is_unsupported(self) -> None:
        """检查游戏版本与已验证指纹不符时明确不支持，并返回空。"""
        registry = GameAdapterRegistry([FakeAdapter()])
        match = registry.find("TestGame.exe", "b" * 64)
        self.assertIsNotNone(match)
        self.assertFalse(match.usable)
        self.assertIn("不支持当前游戏版本", match.reason)

    def test_unknown_executable_has_no_match(self) -> None:
        """检查未登记的程序名不匹配任何适配器，并返回空。"""
        registry = GameAdapterRegistry([FakeAdapter()])
        self.assertIsNone(registry.find("Other.exe", "f" * 64))

    def test_register_replaces_same_adapter_id(self) -> None:
        """检查同标识重复登记时保留最新实现，并返回空。"""
        registry = GameAdapterRegistry()
        registry.register(FakeAdapter(address=0x1000))
        registry.register(FakeAdapter(address=0x2000))
        self.assertEqual(len(registry.describe()), 1)
        adapter = registry.find_by_id("test_lua")
        self.assertIsNotNone(adapter)
        self.assertEqual(adapter.locate(1, ("save", "gold")), 0x2000)

    def test_find_by_id_returns_none_for_unknown(self) -> None:
        """检查未知适配器标识返回空值，并返回空。"""
        self.assertIsNone(GameAdapterRegistry().find_by_id("missing"))


class SemanticLocatorTest(unittest.TestCase):
    """验证地址定位器只依赖注册表，不再写死具体游戏。"""

    def setUp(self) -> None:
        """准备注册了测试适配器的定位器，完成后返回空。"""
        self.adapter = FakeAdapter(address=0x1234)
        self.locator = WindowsAddressLocator(
            adapters=GameAdapterRegistry([self.adapter])
        )

    def test_builds_semantic_locator_for_matching_address(self) -> None:
        """检查地址一致时生成语义定位器，并返回空。"""
        locators = self.locator.build_game_locator(
            1,
            0x1234,
            MemoryValueType.DOUBLE,
            "TestGame.exe",
            "gold",
            "金币",
            "f" * 64,
        )
        self.assertEqual(
            locators,
            (LuaTableLocator(adapter="test_lua", path=("save", "gold")),),
        )

    def test_rejects_when_address_does_not_match(self) -> None:
        """检查适配器定位结果与扫描地址不一致时放弃生成，并返回空。"""
        locators = self.locator.build_game_locator(
            1,
            0x9999,
            MemoryValueType.DOUBLE,
            "TestGame.exe",
            "gold",
            "金币",
            "f" * 64,
        )
        self.assertEqual(locators, ())

    def test_rejects_unsupported_version(self) -> None:
        """检查版本不支持时不调用适配器定位，并返回空。"""
        locators = self.locator.build_game_locator(
            1,
            0x1234,
            MemoryValueType.DOUBLE,
            "TestGame.exe",
            "gold",
            "金币",
            "b" * 64,
        )
        self.assertEqual(locators, ())
        self.assertEqual(self.adapter.locate_calls, 0)

    def test_unknown_field_has_no_locator(self) -> None:
        """检查适配器不支持的字段不生成定位器，并返回空。"""
        locators = self.locator.build_game_locator(
            1,
            0x1234,
            MemoryValueType.DOUBLE,
            "TestGame.exe",
            "health",
            "生命值",
            "f" * 64,
        )
        self.assertEqual(locators, ())

    def test_adapter_note_explains_version_mismatch(self) -> None:
        """检查版本不符时能给出可读原因，并返回空。"""
        note = self.locator.game_adapter_note("TestGame.exe", "b" * 64)
        self.assertIn("不支持当前游戏版本", note)


if __name__ == "__main__":
    unittest.main()
