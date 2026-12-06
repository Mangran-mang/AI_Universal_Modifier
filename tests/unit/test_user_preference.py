"""用户长期偏好存储的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.user_preference import (
    MAX_PREFERENCE_CHARS,
    MAX_PREFERENCES,
)
from universal_modifier.infrastructure.persistence.preferences.json_user_preference import (
    JsonUserPreferenceRepository,
)


class JsonUserPreferenceRepositoryTest(unittest.TestCase):
    """验证偏好写入、去重、上限和损坏恢复。"""

    def setUp(self) -> None:
        """为每个用例创建独立的临时数据目录。"""
        self._directory = tempfile.TemporaryDirectory()
        self.root = Path(self._directory.name)
        self.repository = JsonUserPreferenceRepository(self.root)

    def tearDown(self) -> None:
        """清理临时目录。"""
        self._directory.cleanup()

    def test_add_and_load_round_trip(self) -> None:
        """检查保存的偏好能被重新读取。"""
        record = self.repository.add("  只在单人模式下修改  ")
        loaded = self.repository.load()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].text, "只在单人模式下修改")
        self.assertEqual(loaded[0].id, record.id)

    def test_duplicate_text_is_not_written_twice(self) -> None:
        """检查重复内容返回已有记录，文件里只保留一条。"""
        first = self.repository.add("不要改存档文件")
        second = self.repository.add("不要改存档文件")
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.repository.load()), 1)

    def test_empty_text_is_rejected(self) -> None:
        """检查空内容被拒绝。"""
        with self.assertRaises(ValueError):
            self.repository.add("   ")

    def test_oldest_preferences_are_dropped_at_limit(self) -> None:
        """检查超过上限时保留最新的记录。"""
        for index in range(MAX_PREFERENCES + 3):
            self.repository.add(f"偏好 {index}")
        loaded = self.repository.load()
        self.assertEqual(len(loaded), MAX_PREFERENCES)
        self.assertEqual(loaded[0].text, "偏好 3")
        self.assertEqual(loaded[-1].text, f"偏好 {MAX_PREFERENCES + 2}")

    def test_long_text_is_truncated(self) -> None:
        """检查超长内容被截断到上限。"""
        record = self.repository.add("长" * (MAX_PREFERENCE_CHARS + 50))
        self.assertEqual(len(record.text), MAX_PREFERENCE_CHARS)

    def test_remove_deletes_only_target(self) -> None:
        """检查删除只影响指定记录。"""
        first = self.repository.add("第一条")
        self.repository.add("第二条")
        self.assertTrue(self.repository.remove(first.id))
        self.assertEqual([item.text for item in self.repository.load()], ["第二条"])
        self.assertFalse(self.repository.remove(first.id))

    def test_broken_file_is_backed_up_before_overwrite(self) -> None:
        """检查损坏文件先留档再写入，不静默丢弃原内容。"""
        path = self.root / "用户偏好.json"
        path.write_text("{不是合法 JSON", encoding="utf-8")
        self.assertEqual(self.repository.load(), [])
        self.repository.add("新的偏好")
        self.assertTrue((self.root / "用户偏好.json.broken").exists())
        self.assertEqual([item.text for item in self.repository.load()], ["新的偏好"])


if __name__ == "__main__":
    unittest.main()
