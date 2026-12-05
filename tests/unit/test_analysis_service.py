"""资源分析服务与后端的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.application.services.analysis_service import AnalysisService


class FakeBackend:
    """只在内存里应答的分析后端，用于验证选择逻辑。"""

    key = "fake"
    label = "假后端"
    purpose = "测试用"

    def __init__(self, available: bool = True) -> None:
        """设置可用状态，初始化后返回空。"""
        self._available = available

    @property
    def available(self) -> bool:
        """返回可用状态。"""
        return self._available

    def supports(self, path: Path) -> bool:
        """只接受 .bundle 文件。"""
        return path.suffix == ".bundle"

    def list_entries(self, path: Path, limit: int = 80) -> tuple[str, ...]:
        """返回固定条目。"""
        return ("a.lua.txt", "b.json")[:limit]

    def read_text_entry(
        self,
        path: Path,
        entry: str,
        max_bytes: int = 262_144,
    ) -> str:
        """返回固定文本。"""
        return f"{entry} 的内容"


class AnalysisServiceTest(unittest.TestCase):
    """验证后端选择与只读操作。"""

    def setUp(self) -> None:
        """准备临时目录与示例文件，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.bundle = self.root / "assets.bundle"
        self.bundle.write_bytes(b"\x00" * 16)
        self.plain = self.root / "save.json"
        self.plain.write_text("{}", encoding="utf-8")

    def test_selects_backend_by_suffix(self) -> None:
        """检查按后缀选到对应后端，并返回空。"""
        service = AnalysisService((FakeBackend(),))
        self.assertIsNotNone(service.backend_for(self.bundle))
        self.assertIsNone(service.backend_for(self.plain))

    def test_unavailable_backend_is_skipped(self) -> None:
        """检查不可用后端不会被选中，并返回空。"""
        service = AnalysisService((FakeBackend(available=False),))
        self.assertIsNone(service.backend_for(self.bundle))
        self.assertEqual(service.available(), ())

    def test_lists_and_reads_entries(self) -> None:
        """检查能列出条目并读出文本，并返回空。"""
        service = AnalysisService((FakeBackend(),))
        entries = service.list_entries(self.bundle)
        self.assertEqual(entries, ("a.lua.txt", "b.json"))
        self.assertIn("a.lua.txt", service.read_text(self.bundle, "a.lua.txt"))

    def test_unsupported_file_raises(self) -> None:
        """检查不支持的格式抛出可读错误，并返回空。"""
        service = AnalysisService((FakeBackend(),))
        with self.assertRaises(ValueError) as context:
            service.list_entries(self.plain)
        self.assertIn("不是当前可解析", str(context.exception))

    def test_describe_reports_state(self) -> None:
        """检查说明文本标出可用状态，并返回空。"""
        service = AnalysisService((FakeBackend(), FakeBackend(available=False)))
        text = service.describe()
        self.assertIn("可用", text)
        self.assertIn("不可用", text)

    def test_empty_service_is_safe(self) -> None:
        """检查未注册后端时给出明确说明，并返回空。"""
        service = AnalysisService()
        self.assertEqual(service.available(), ())
        self.assertIn("没有可用", service.describe())


if __name__ == "__main__":
    unittest.main()
