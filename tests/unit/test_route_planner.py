"""路线规划的单元测试。"""

import unittest
from pathlib import Path

from universal_modifier.application.services.route_planner import plan_route
from universal_modifier.domain.models.game_profile import (
    GameProfile,
    ModificationRoute,
    SaveCandidate,
    SaveLocationKind,
)
from universal_modifier.domain.models.game_support import (
    GameSupportReport,
    SupportVerdict,
)


def make_profile(**overrides) -> GameProfile:
    """构造一个默认的离线游戏画像，返回画像对象。"""
    data = {
        "name": "测试游戏",
        "engine": "Unity",
        "executable_name": "Game.exe",
        "executable_sha256": "a" * 64,
        "support": GameSupportReport(verdict=SupportVerdict.OFFLINE_LIKELY),
    }
    data.update(overrides)
    return GameProfile(**data)


class RoutePlannerTest(unittest.TestCase):
    """验证四种路线的选择条件。"""

    def test_refuses_when_anticheat_found(self) -> None:
        """检查反作弊游戏直接返回拒绝路线，并返回空。"""
        profile = make_profile(
            support=GameSupportReport(
                verdict=SupportVerdict.REFUSED,
                reasons=("存在反作弊模块",),
            )
        )
        plan = plan_route(profile)
        self.assertIs(plan.route, ModificationRoute.REFUSED)
        self.assertIn("不支持修改", plan.label)
        self.assertTrue(plan.warnings)

    def test_prefers_save_file_when_editable_files_exist(self) -> None:
        """检查存在可编辑存档时优先走文件路线，并返回空。"""
        candidate = SaveCandidate(
            kind=SaveLocationKind.LOCAL_LOW,
            path=Path("C:/Users/test/AppData/LocalLow/Vendor/Game"),
            file_count=3,
            editable_files=("save.json",),
        )
        plan = plan_route(make_profile(save_candidates=(candidate,)))
        self.assertIs(plan.route, ModificationRoute.SAVE_FILE)
        self.assertEqual(plan.confidence, "高")
        self.assertTrue(any("save.json" in item for item in plan.reasons))

    def test_uses_adapter_before_generic_scan(self) -> None:
        """检查有语义适配器时优先适配器路线，并返回空。"""
        plan = plan_route(make_profile(adapter_available=True))
        self.assertIs(plan.route, ModificationRoute.SEMANTIC_ADAPTER)

    def test_install_database_can_be_inspected_before_scanning(self) -> None:
        plan = plan_route(make_profile(install_config_files=("slots/main.sqlite3",)))
        self.assertIs(plan.route, ModificationRoute.SAVE_FILE)
        self.assertIn("location=install", plan.reasons[0])
        self.assertTrue(any("inspect_sqlite" in step for step in plan.steps))

    def test_falls_back_to_memory_scan(self) -> None:
        """检查没有存档也没有适配器时走内存扫描，并返回空。"""
        plan = plan_route(make_profile())
        self.assertIs(plan.route, ModificationRoute.MEMORY_SCAN)
        self.assertEqual(plan.confidence, "中")
        self.assertTrue(plan.steps)

    def test_cloud_component_does_not_change_local_route(self) -> None:
        profile = make_profile(
            support=GameSupportReport(
                verdict=SupportVerdict.ONLINE_SUSPECTED,
                reasons=("含内购组件",),
            )
        )
        plan = plan_route(profile)
        self.assertIs(plan.route, ModificationRoute.MEMORY_SCAN)
        self.assertEqual(plan, plan_route(make_profile()))

    def test_save_directory_without_editable_file_stays_on_memory(self) -> None:
        """检查只找到二进制存档时仍走内存路线，并返回空。"""
        candidate = SaveCandidate(
            kind=SaveLocationKind.ROAMING,
            path=Path("C:/Users/test/AppData/Roaming/Vendor/Game"),
            file_count=2,
            editable_files=(),
        )
        plan = plan_route(make_profile(save_candidates=(candidate,)))
        self.assertIs(plan.route, ModificationRoute.MEMORY_SCAN)
        self.assertTrue(any("没有可直接编辑" in item for item in plan.reasons))


if __name__ == "__main__":
    unittest.main()
