"""模型配置存储的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.infrastructure.config.model_settings import (
    MODEL_PRESETS,
    ModelSettings,
    ModelSettingsStore,
    is_valid_base_url,
)


class ModelSettingsStoreTest(unittest.TestCase):
    """验证首次启动状态和模型设置持久化。"""

    def test_first_launch_and_save(self) -> None:
        """检查首次读取为空、保存后可恢复，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            store = ModelSettingsStore(path)
            self.assertIsNone(store.load())
            expected = ModelSettings.from_preset(MODEL_PRESETS[0])
            store.save(expected)
            self.assertEqual(store.load(), expected)

    def test_search_requires_opt_in(self) -> None:
        from dataclasses import replace
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            store = ModelSettingsStore(path)
            path.write_text('{"preset_id":"deepseek-chat","web_search_enabled":"true"}', encoding="utf-8")
            self.assertFalse(store.load().web_search_enabled)
            store.save(replace(store.load(), web_search_enabled=True))
            self.assertTrue(store.load().web_search_enabled)

    def test_invalid_configuration_returns_none(self) -> None:
        """检查损坏配置被当作首次启动处理，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            path.write_text("不是有效的配置", encoding="utf-8")
            self.assertIsNone(ModelSettingsStore(path).load())

    def test_old_model_is_migrated_to_current_alias(self) -> None:
        """检查旧模型自动迁移为当前 Flash 标识，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            path.write_text(
                '{"preset_id":"deepseek-chat","display_name":"DeepSeek 通用对话","model_name":"deepseek-chat"}',
                encoding="utf-8",
            )
            settings = ModelSettingsStore(path).load()
            self.assertIsNotNone(settings)
            self.assertEqual(settings.preset_id, "deepseek-flash")
            self.assertEqual(settings.display_name, "deepseek-flash")
            self.assertEqual(settings.base_url, "https://api.deepseek.com")

    def test_custom_model_with_url_round_trip(self) -> None:
        """检查自定义模型标识和 URL 可保存并恢复，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            expected = ModelSettings(
                preset_id="custom",
                display_name="my-model",
                model_name="my-model",
                base_url="https://example.com/v1",
            )
            store = ModelSettingsStore(path)
            store.save(expected)
            self.assertEqual(store.load(), expected)

    def test_base_url_validation(self) -> None:
        """检查合法和非法接口地址，并返回空。"""
        self.assertTrue(is_valid_base_url("https://example.com/v1"))
        self.assertFalse(is_valid_base_url("example.com"))
        self.assertFalse(is_valid_base_url("ftp://example.com"))

    def test_generation_options_round_trip(self) -> None:
        """检查思考强度、输出上限和上下文条数可保存并恢复。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            expected = ModelSettings(
                preset_id="deepseek-flash",
                display_name="deepseek-flash",
                model_name="deepseek-flash",
                base_url="https://api.deepseek.com",
                thinking_enabled=False,
                reasoning_effort="max",
                max_output_tokens=4096,
                context_messages=24,
            )
            store = ModelSettingsStore(path)
            store.save(expected)
            self.assertEqual(store.load(), expected)

    def test_missing_generation_fields_fall_back_to_defaults(self) -> None:
        """检查老配置文件没有生成参数时使用默认值。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            path.write_text(
                '{"preset_id":"deepseek-flash","display_name":"deepseek-flash",'
                '"model_name":"deepseek-flash","base_url":"https://api.deepseek.com"}',
                encoding="utf-8",
            )
            settings = ModelSettingsStore(path).load()
            self.assertIsNotNone(settings)
            self.assertTrue(settings.thinking_enabled)
            self.assertEqual(settings.reasoning_effort, "high")
            self.assertEqual(settings.max_output_tokens, 0)
            self.assertEqual(settings.context_messages, 16)

    def test_invalid_generation_values_are_normalized(self) -> None:
        """检查非法思考强度和越界数字被收敛到合法范围。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "设置.json"
            path.write_text(
                '{"preset_id":"deepseek-flash","display_name":"deepseek-flash",'
                '"model_name":"deepseek-flash","base_url":"https://api.deepseek.com",'
                '"reasoning_effort":"疯狂","max_output_tokens":-5,'
                '"context_messages":9999,"thinking_enabled":"yes"}',
                encoding="utf-8",
            )
            settings = ModelSettingsStore(path).load()
            self.assertIsNotNone(settings)
            self.assertEqual(settings.reasoning_effort, "high")
            self.assertEqual(settings.max_output_tokens, 0)
            self.assertEqual(settings.context_messages, 40)
            self.assertTrue(settings.thinking_enabled)


if __name__ == "__main__":
    unittest.main()
