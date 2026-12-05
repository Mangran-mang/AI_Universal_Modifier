"""游戏支持范围检测的单元测试。"""

import json
import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.game_support import SupportVerdict
from universal_modifier.infrastructure.game.diagnostics.game_support import (
    DirectoryGameSupportInspector,
)


class GameSupportInspectorTest(unittest.TestCase):
    """验证反作弊、云服务和普通单机三种情况。"""

    def setUp(self) -> None:
        """创建临时游戏目录，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.inspector = DirectoryGameSupportInspector()

    def test_plain_directory_is_supported(self) -> None:
        """检查普通目录被判定为可尝试，并返回空。"""
        (self.root / "Game.exe").write_bytes(b"MZ")
        (self.root / "Game_Data").mkdir()
        report = self.inspector.inspect(self.root)
        self.assertIs(report.verdict, SupportVerdict.OFFLINE_LIKELY)
        self.assertEqual(report.markers, ())
        self.assertIn("可以按单机游戏流程尝试", report.summary)

    def test_anticheat_module_is_refused(self) -> None:
        """检查存在反作弊模块时直接拒绝，并返回空。"""
        (self.root / "EasyAntiCheat").mkdir()
        (self.root / "EasyAntiCheat" / "EasyAntiCheat_x64.dll").write_bytes(b"x")
        report = self.inspector.inspect(self.root)
        self.assertIs(report.verdict, SupportVerdict.REFUSED)
        self.assertIn("不会尝试修改", report.summary)
        self.assertTrue(report.markers)

    def test_purchasing_package_marks_online(self) -> None:
        """检查 Unity 内购包被识别为疑似联网，并返回空。"""
        streaming = self.root / "Game_Data" / "StreamingAssets"
        streaming.mkdir(parents=True)
        (streaming / "UnityServicesProjectConfiguration.json").write_text(
            json.dumps(
                {
                    "Keys": ["com.unity.services.core"],
                    "Values": [{"m_Value": "com.unity.services.core;com.unity.purchasing"}],
                }
            ),
            encoding="utf-8",
        )
        report = self.inspector.inspect(self.root)
        self.assertIs(report.verdict, SupportVerdict.ONLINE_SUSPECTED)
        self.assertIn("可继续检查本地数据", report.summary)

    def test_firebase_config_marks_online(self) -> None:
        """检查存在 Firebase 配置时判定为疑似联网，并返回空。"""
        (self.root / "google-services-desktop.json").write_text("{}", encoding="utf-8")
        report = self.inspector.inspect(self.root)
        self.assertIs(report.verdict, SupportVerdict.ONLINE_SUSPECTED)

    def test_plain_unity_services_without_purchasing_is_supported(self) -> None:
        """检查只有基础云服务、没有内购时仍可尝试，并返回空。"""
        streaming = self.root / "Game_Data" / "StreamingAssets"
        streaming.mkdir(parents=True)
        (streaming / "UnityServicesProjectConfiguration.json").write_text(
            json.dumps({"Keys": ["com.unity.services.core.version"]}),
            encoding="utf-8",
        )
        report = self.inspector.inspect(self.root)
        self.assertIs(report.verdict, SupportVerdict.OFFLINE_LIKELY)


if __name__ == "__main__":
    unittest.main()
