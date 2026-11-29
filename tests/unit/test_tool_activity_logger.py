"""工具行为日志的脱敏和写入测试。"""

import json
import tempfile
import unittest
import uuid
from pathlib import Path

from universal_modifier.infrastructure.agent.runtime.tool_activity_logger import ToolActivityLogger


class ToolActivityLoggerTest(unittest.TestCase):
    """验证工具开始、结束、错误和脱敏记录。"""

    def test_logs_sanitized_tool_lifecycle(self) -> None:
        """检查密钥脱敏、结果截断和耗时字段，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "工具调用.jsonl"
            logger = ToolActivityLogger(path)
            run_id = uuid.uuid4()
            logger.on_tool_start(
                {"name": "scan_game_value"},
                "",
                run_id=run_id,
                inputs={"value": "100", "token": "sk-1234567890abcdef"},
            )
            logger.on_tool_end("扫描完成 " + "结" * 900, run_id=run_id)
            error_id = uuid.uuid4()
            logger.on_tool_error(RuntimeError("进程已退出"), run_id=error_id)

            entries = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(entries), 3)
            self.assertEqual(entries[0]["事件"], "开始")
            self.assertEqual(entries[0]["参数"]["token"], "[密钥已脱敏]")
            self.assertEqual(entries[1]["事件"], "结束")
            self.assertIn("耗时毫秒", entries[1])
            self.assertIn("[已截断]", entries[1]["结果"])
            self.assertEqual(entries[2]["事件"], "错误")
            self.assertIn("进程已退出", entries[2]["错误"])

            logger.log_agent_error(RuntimeError("Event loop is closed"))
            agent_error = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual(agent_error["事件"], "智能体错误")
            self.assertIn("Event loop is closed", agent_error["错误"])
            self.assertIn("Event loop is closed", agent_error["堆栈"])


if __name__ == "__main__":
    unittest.main()
