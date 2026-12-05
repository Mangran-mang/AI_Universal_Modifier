"""定位规则优先级的单元测试。

解析时按顺序取第一个成功的规则，所以顺序决定了实际用哪条：
目标在模块内用模块偏移（精确且便宜），否则指针链优先于 AOB。
"""

import unittest
from pathlib import Path

from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.domain.models.locator import (
    AobLocator,
    ModuleOffsetLocator,
    PointerChainLocator,
)
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.locator.game_runtime import (
    GameRuntimeStatus,
)

CHAIN = PointerChainLocator(
    module_name="Game.exe",
    static_offset=0x1000,
    offsets=(0x8, 0x10),
    pointer_size=8,
)
AOB = AobLocator(pattern="0102", offset_to_target=0x20, module_name="Game.exe")


class _FakeLocators:
    """按配置返回模块偏移、AOB 与指针链的测试替身。"""

    def __init__(self, inside_module: bool, chains: tuple = (CHAIN,)) -> None:
        """设置是否在模块内以及返回的链，初始化后返回空。"""
        self.inside_module = inside_module
        self.chains = chains
        self.chain_calls = 0

    def build_locators(self, process_id: int, address: int, memory_type):
        """返回模块偏移（可选）与一条 AOB，模拟短规则。"""
        if self.inside_module:
            return (ModuleOffsetLocator(module_name="Game.exe", offset=0x20), AOB)
        return (AOB,)

    def build_pointer_chains(self, process_id: int, address: int, pointer_size=8):
        """返回预设的指针链，并记录调用次数。"""
        self.chain_calls += 1
        return self.chains


def make_status() -> GameRuntimeStatus:
    """构造一个运行中的进程状态，返回状态对象。"""
    return GameRuntimeStatus(
        running=True,
        process_id=1234,
        process_name="Game.exe",
        architecture="x64",
        engine="Unity",
        executable_path=Path("Game.exe"),
        message="",
        executable_sha256="a" * 64,
    )


def make_service(provider: _FakeLocators) -> GameToolService:
    """用最少的依赖装配服务，返回服务对象。"""
    return GameToolService(
        workspace=GameWorkspace(
            name="测试游戏", executable_path=Path("Game.exe"), directory=Path(".")
        ),
        runtime=None,
        memory=None,
        scan_sessions=None,
        modifiers=None,
        engine=None,
        experiences=None,
        locators=provider,
    )


class LocatorPriorityTest(unittest.TestCase):
    """验证指针链排在 AOB 之前，模块内则跳过链搜索。"""

    def test_chain_comes_before_aob(self) -> None:
        """检查堆地址上指针链排在 AOB 前面，并返回空。"""
        provider = _FakeLocators(inside_module=False)
        service = make_service(provider)
        candidates = service._build_locator_candidates(
            make_status(), MemoryValueType.INT32, (0x50000000,)
        )
        self.assertEqual(provider.chain_calls, 1)
        self.assertIsInstance(candidates[0].locators[0], PointerChainLocator)
        self.assertIsInstance(candidates[0].locators[-1], AobLocator)

    def test_module_address_skips_chain_search(self) -> None:
        """检查模块内地址不会去搜链，并返回空。"""
        provider = _FakeLocators(inside_module=True)
        service = make_service(provider)
        candidates = service._build_locator_candidates(
            make_status(), MemoryValueType.INT32, (0x40000020,)
        )
        self.assertEqual(provider.chain_calls, 0)
        self.assertIsInstance(candidates[0].locators[0], ModuleOffsetLocator)

    def test_keeps_aob_when_no_chain_found(self) -> None:
        """检查没有链时仍保留 AOB 作为兜底，并返回空。"""
        provider = _FakeLocators(inside_module=False, chains=())
        service = make_service(provider)
        candidates = service._build_locator_candidates(
            make_status(), MemoryValueType.INT32, (0x50000000,)
        )
        self.assertEqual(len(candidates[0].locators), 1)
        self.assertIsInstance(candidates[0].locators[0], AobLocator)


if __name__ == "__main__":
    unittest.main()
