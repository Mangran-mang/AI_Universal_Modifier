"""真实 spawn 子进程与离线模型的端到端测试，不读取玩家数据。"""

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from langchain_core.messages import AIMessage, AIMessageChunk
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

from universal_modifier.bootstrap.agent_container import build_game_agent_session
from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.domain.models.task_state import TurnContext
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings
from universal_modifier.ui.desktop.async_runtime import AsyncTaskRunner
from universal_modifier.ui.desktop.backend_client import ProcessBackend
from universal_modifier.ui.desktop.main_window import MainWindow
from universal_modifier.ui.desktop.workers import AgentChatWorker


def offline_session(workspace, root):
    session = build_game_agent_session(workspace, root)
    tools = {tool.name: tool for tool in session.toolkit.tools}

    class Model:
        async def astream(self, payload, config, **kwargs):
            text = payload["messages"][-1].content
            yield "messages", (AIMessageChunk(content="收到"), {})
            if text == "crash":
                os._exit(23)
            if text == "wait":
                await asyncio.sleep(30)
            if text == "sync":
                await asyncio.to_thread(time.sleep, 0.5)
            if text == "compute":
                end = time.monotonic() + 0.6
                while time.monotonic() < end:
                    sum(i*i for i in range(1000))
            if text == "edit":
                reply = await tools["apply_file_change"].ainvoke(dict(
                    relative_path="test.ini", file_format="ini", selector="gold",
                    expected_current="100", new_value="200",
                ), config=config)
            else:
                reply = f"{os.getpid()}/{len(payload['messages'])}"
            yield "values", {"messages": [AIMessage(content=reply)]}

    session._agent_builder = lambda *_: Model()
    return session


class ProcessBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.runner = AsyncTaskRunner()
        cls.addClassCleanup(cls.runner.shutdown)
        cls.backend = ProcessBackend(cls.root / "data", offline_session)
        cls.addClassCleanup(cls.backend.shutdown)
        cls.settings = ModelSettings.from_preset(MODEL_PRESETS[0])

    def setUp(self):
        game = self.root / self._testMethodName
        game.mkdir()
        self.workspace = GameWorkspace("测试", None, game)
        self.session = self.backend.session(self.workspace)
        self.session.library("load", "", "")

    def worker(self, text, mode="persistent"):
        worker = AgentChatWorker(
            self.session, text, self.settings, "offline", self.runner, turn_context=TurnContext(mode),
        )
        self.events = []
        worker.completed.connect(lambda result: self.events.append(result.reply))
        worker.failed.connect(lambda error: self.events.append(error))
        worker.cancelled.connect(lambda: self.events.append("cancelled"))
        worker.start()
        return worker

    def finish(self, worker):
        self.assertTrue(worker.wait(10000))
        self.app.processEvents()
        self.assertEqual(len(self.events), 1)
        return self.events[0]

    def test_same_child_history_reset_and_ui_heartbeat(self):
        pid = self.backend.pid
        self.assertNotEqual(pid, os.getpid())
        worker = self.worker("compute")
        ticks = []
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(time.monotonic()))
        timer.start(16)
        deadline = time.monotonic() + 8
        while worker.isRunning() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.002)
        timer.stop()
        self.assertEqual(self.finish(worker), f"{pid}/1")
        self.assertGreater(len(ticks), 5)
        self.assertEqual(worker.drain_tokens(), "收到")
        self.assertEqual(self.finish(self.worker("next")), f"{pid}/3")
        self.session.reset("goal")
        self.assertEqual(self.finish(self.worker("new")), f"{pid}/1")

    def test_confirm_deny_cancel_and_activity(self):
        path = self.workspace.directory / "test.ini"
        for choice in ("single", "deny", "cancel", "accept"):
            path.write_bytes(b"gold=100\n")
            worker = self.worker("edit", "single" if choice == "single" else "persistent")
            end = time.monotonic() + 8
            prompt = None
            while worker.isRunning() and time.monotonic() < end:
                prompt = worker.next_write_prompt()
                if prompt:
                    break
                time.sleep(0.01)
            if choice == "single":
                self.assertIsNone(prompt)
            else:
                self.assertIsNotNone(prompt)
                preview, response = prompt
                self.assertEqual(preview.path, path.resolve())
                if choice == "cancel":
                    worker.cancel()
                response.set_result(choice != "deny")
            reply = self.finish(worker)
            if choice == "cancel":
                self.assertEqual(reply, "cancelled")
            else:
                self.assertEqual(reply.startswith("状态：ok"), choice == "accept", reply)
                activity = worker.activity.drain()
                self.assertEqual(len(activity), 2)
                self.assertEqual(activity[0].run_id, activity[1].run_id)
            self.assertEqual(path.read_bytes(), b"gold=200\n" if choice == "accept" else b"gold=100\n")

    def test_cancel_then_reuse(self):
        worker = self.worker("wait")
        deadline = time.monotonic() + 5
        while not worker.drain_tokens() and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.cancel()
        self.assertEqual(self.finish(worker), "cancelled")
        self.assertEqual(self.finish(self.worker("next")), f"{self.backend.pid}/1")

    def test_cancel_waits_for_running_sync_work(self):
        worker = self.worker("sync")
        deadline = time.monotonic() + 5
        while not worker.drain_tokens() and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.cancel()
        self.assertFalse(worker.wait(100))
        self.assertEqual(self.finish(worker), "cancelled")

    def test_desktop_round_trip(self):
        keys = SimpleNamespace(load_all=lambda ids: {ids[0]: "offline"})
        window = MainWindow(None, GameSelectionService(None), self.settings, keys, None,
                            self.backend.session, backend=self.backend)
        self.addCleanup(window.close)

        def complete():
            end = time.monotonic() + 10
            while (window._page_jobs or window._agent_worker) and time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.005)
            self.assertFalse(window._page_jobs or window._agent_worker)

        window.activate_workspace(self.workspace)
        complete()
        page = window.current_session
        self.assertTrue(page.isEnabled())
        path = self.workspace.directory / "test.ini"
        path.write_bytes(b"gold=100\n")
        with patch("universal_modifier.ui.desktop.main_window.confirm_write", return_value=True) as prompt:
            window.handle_user_message("edit")
            complete()
        self.assertEqual(prompt.call_count, 1)
        self.assertEqual(path.read_bytes(), b"gold=200\n")
        self.assertIn("持久修改器", page.chat_panel.game_tip.text())
        self.assertEqual(page.chat_panel.activity.steps.count(), 1)
        window.handle_new_run(page)
        complete()
        self.assertEqual(page.modification_intent, "")
        self.assertEqual(page.context_messages, ())
        window.show()
        window.handle_user_message("wait")
        deadline = time.monotonic() + 5
        while not window._agent_worker.drain_tokens() and time.monotonic() < deadline:
            time.sleep(0.005)
        window.close()
        while window.isVisible() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(window.isVisible())

    def test_workspace_isolation_and_backend_services(self):
        first = self.finish(self.worker("first"))
        self.assertEqual(first, f"{self.backend.pid}/1")
        fixture = self.workspace.directory / "Demo.exe"
        fixture.write_bytes(b"offline fixture for identity digest")
        workspace = GameWorkspace("另一个会话", fixture, self.workspace.directory)
        other = self.backend.session(workspace)
        items, _ = other.library("load", "", "")
        self.assertEqual(items, [])
        self.assertEqual(other.task_state.turns, 0)
        self.assertEqual(self.session.task_state.turns, 1)
        self.assertEqual(self.backend.packs(workspace).list_packs(), [])
        with self.assertRaisesRegex(RuntimeError, "找不到这个修改器"):
            self.runner.run(other.validate_persistent_modifier("missing", {}))
        with self.assertRaisesRegex(RuntimeError, "找不到这个修改器"):
            self.runner.run(other.apply_modifier("missing", {}, "test", False))
        self.backend.call("release", workspace)
        self.assertEqual(self.finish(self.worker("second")), f"{self.backend.pid}/3")

    def test_disconnect_does_not_replay_and_next_request_recovers(self):
        before = self.backend.pid
        self.assertEqual(self.finish(self.worker("first")), f"{before}/1")
        self.assertIn("计算进程已断开", self.finish(self.worker("crash")))
        reply = self.finish(self.worker("continue"))
        self.assertNotEqual(before, self.backend.pid)
        self.assertEqual(reply, f"{self.backend.pid}/3")
