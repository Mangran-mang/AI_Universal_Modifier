"""任务进度持久化测试。"""

import json
from unittest.mock import patch
from universal_modifier.domain.models.task_state import TurnContext
import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.task_state import TaskState, ToolTraceEntry
from universal_modifier.infrastructure.persistence.tasks.task_state_store import (
    JsonTaskStateRepository,
)


class TaskStateStoreTest(unittest.TestCase):
    """验证任务进度能落盘、读回并容忍损坏文件。"""

    def test_round_trip_keeps_progress(self) -> None:
        """检查保存后能还原侦察状态、路线和工具轨迹。"""
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            state = TaskState(workspace_id="ws-1").next_turn(
                inspected=True,
                planned=True,
                route="memory_scan",
                scan_summary="候选 37 个",
                open_question="金币现在是多少？",
                interrupted=True,
                tried_routes=("save_file",),
                tool_trace=(ToolTraceEntry("scan_game_value", "ambiguous", "候选 37 个"),),
            )
            store.save(state)

            loaded = store.load("ws-1")
            self.assertIsNotNone(loaded)
            self.assertTrue(loaded.inspected)
            self.assertTrue(loaded.interrupted)
            self.assertIn("没有做完", loaded.render())
            self.assertEqual(loaded.route, "memory_scan")
            self.assertEqual(loaded.tried_routes, ("save_file",))
            self.assertEqual(len(loaded.tool_trace), 1)
            self.assertEqual(loaded.tool_trace[0].status, "ambiguous")

    def test_goal_survives_restart_without_confusing_current_and_target(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            state = TaskState(workspace_id="demo").with_input("把金币改成 10000", TurnContext("single"))
            store.save(state.with_input("现在是 420", TurnContext("single")))
            restored = store.load("demo")
            self.assertEqual(restored.subject, "金币")
            self.assertEqual(restored.intent, "single")
            self.assertEqual(restored.target_value, "10000")
            self.assertEqual(restored.last_observation, "420")
            changed = restored.with_input("帮我改血量", TurnContext("single"))
            self.assertEqual(changed.subject, "血量")
            self.assertFalse(changed.target_value or changed.last_observation)

    def test_failed_replace_keeps_previous_task(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            state = TaskState(workspace_id="demo")
            store.save(state)
            with patch("os.replace", side_effect=OSError("busy")):
                store.save(state.next_turn())
            self.assertEqual(store.load("demo").turns, 0)
            self.assertEqual(len(list(Path(folder).iterdir())), 1)

    def test_corrupt_file_is_ignored(self) -> None:
        """检查损坏的 JSON 不会抛出异常，只当作没有记录。"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ws-2.json"
            path.write_text("{不是合法 json", encoding="utf-8")
            store = JsonTaskStateRepository(Path(folder))
            self.assertIsNone(store.load("ws-2"))

    def test_unsafe_workspace_id_is_not_written(self) -> None:
        """检查带路径分隔符的标识不会写出到目录之外。"""
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            store.save(TaskState(workspace_id="../逃逸"))
            self.assertEqual(list(Path(folder).iterdir()), [])
            self.assertIsNone(store.load("../逃逸"))

    def test_clear_removes_file(self) -> None:
        """检查清空后读回为空值。"""
        with tempfile.TemporaryDirectory() as folder:
            store = JsonTaskStateRepository(Path(folder))
            store.save(TaskState(workspace_id="ws-3").next_turn(inspected=True))
            store.clear("ws-3")
            self.assertIsNone(store.load("ws-3"))

    def test_unknown_fields_do_not_break_loading(self) -> None:
        """检查旧版本多出来的字段被忽略而不是报错。"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ws-4.json"
            path.write_text(
                json.dumps(
                    {
                        "version": 99,
                        "workspace_id": "ws-4",
                        "inspected": True,
                        "future_field": {"x": 1},
                    }
                ),
                encoding="utf-8",
            )
            store = JsonTaskStateRepository(Path(folder))
            loaded = store.load("ws-4")
            self.assertIsNotNone(loaded)
            self.assertTrue(loaded.inspected)


if __name__ == "__main__":
    unittest.main()
