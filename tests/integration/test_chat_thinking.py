"""对话「思考中」占位与推理过滤的测试。"""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from universal_modifier.infrastructure.agent.runtime.game_agent import (  # noqa: E402
    REASONING_KEYS,
    _is_reasoning_chunk,
)
from universal_modifier.ui.desktop.panels.chat_panel import (  # noqa: E402
    RENDER_STREAM_LIVE,
    THINKING_TEXT,
    ChatPanel,
)


class _FakeChunk:
    """模拟流式片段，只带需要检查的字段。"""

    def __init__(self, content: str = "", **extra) -> None:
        """保存正文与附加字段，初始化后返回空。"""
        self.content = content
        self.additional_kwargs = extra


class ChatThinkingTest(unittest.TestCase):
    """验证玩家只会看到占位与最终结果，不会看到中间碎片。"""

    @classmethod
    def setUpClass(cls) -> None:
        """准备 QApplication，完成后返回空。"""
        cls.app = QApplication.instance() or QApplication([])

    def test_placeholder_until_finish(self) -> None:
        """检查生成过程中只显示占位，结束后才显示全文，并返回空。"""
        self.assertFalse(RENDER_STREAM_LIVE, "默认不应边生成边显示")
        panel = ChatPanel()
        panel.begin_stream()
        # 占位文案后面可能跟着等待秒数，这里只断言前缀
        self.assertTrue(panel._stream_body.toPlainText().startswith(THINKING_TEXT))

        panel.append_stream("金币当前是 212")
        panel.flush_stream()
        self.assertTrue(panel._stream_body.toPlainText().startswith(THINKING_TEXT))

        body = panel._stream_body
        panel.finish_stream("金币当前是 212，想改成多少？")
        self.assertEqual(body.toPlainText(), "金币当前是 212，想改成多少？")

    def test_buffered_chunks_keep_elapsed_time_until_cancel(self) -> None:
        panel = ChatPanel()
        self.addCleanup(panel.close)
        with patch("universal_modifier.ui.desktop.panels.chat_panel.time.monotonic") as clock:
            clock.return_value = 100.0
            panel.begin_stream()
            for seconds in (2, 7):
                clock.return_value = 100.0 + seconds
                panel.append_stream("片段")
                panel.flush_stream()
                self.assertTrue(panel.thinking_timer.isActive())
                panel._tick_thinking()
                self.assertEqual(panel._stream_body.toPlainText(), f"{THINKING_TEXT} {seconds} 秒")
            panel.cancel_stream()
            self.assertFalse(panel.thinking_timer.isActive())
            panel.begin_stream()
            panel._tick_thinking()
            self.assertEqual(panel._stream_body.toPlainText(), f"{THINKING_TEXT} 0 秒")
            panel.cancel_stream()

    @patch("universal_modifier.ui.desktop.panels.chat_panel.RENDER_STREAM_LIVE", True)
    def test_live_text_stops_and_replaces_timer(self) -> None:
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.begin_stream()
        panel.append_stream("正文")
        panel.flush_stream()
        self.assertFalse(panel.thinking_timer.isActive())
        panel._tick_thinking()
        self.assertEqual(panel._stream_body.toPlainText(), "正文")
        panel.finish_stream()

    def test_reasoning_chunks_are_detected(self) -> None:
        """检查各家模型的推理字段都能被识别，并返回空。"""
        for key in REASONING_KEYS:
            chunk = _FakeChunk(**{key: "先看看进程状态"})
            self.assertTrue(_is_reasoning_chunk(chunk), key)
        self.assertFalse(_is_reasoning_chunk(_FakeChunk("正常回复")))
        self.assertFalse(_is_reasoning_chunk(_FakeChunk("", reasoning_content="")))


if __name__ == "__main__":
    unittest.main()
