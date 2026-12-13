"""离线验证操作动效、并行顺序和隐私边界。"""

import os
import unittest
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from universal_modifier.ui.desktop.activity_feed import ActivityFeed
from universal_modifier.ui.desktop.panels.activity_panel import ActivityPanel
from universal_modifier.ui.desktop.path_orbit import PathOrbit


class ActivityPanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = ActivityPanel()
        self.addCleanup(self.panel.close)
        self.panel.start()
        self.feed = ActivityFeed()

    def test_parallel_steps_complete_by_id_without_leaking_payloads(self):
        first, second = uuid4(), uuid4()
        self.feed.on_tool_start({"name": "read_file_field"}, "secret input", run_id=first,
                                inputs={"relative_path": r"C:\private\save.ini", "selector": "secret"})
        self.feed.on_tool_start({"name": "inspect_game"}, "", run_id=second)
        self.feed.on_tool_end("状态：need_observation（需要观察）\\n摘要：secret", run_id=second)
        self.panel.consume(self.feed.drain())
        self.assertIn("save.ini", self.panel.header.text())
        self.assertIn("进行中", self.panel.steps.item(0).text())
        self.assertIn("待观察", self.panel.steps.item(1).text())
        self.feed.on_tool_error(ValueError("secret"), run_id=first)
        self.panel.consume(self.feed.drain())
        self.assertIn("出错", self.panel.steps.item(0).text())
        for i in range(2):
            text = self.panel.steps.item(i).toolTip()
            self.assertNotIn("private", text)
            self.assertNotIn("secret", text)
        self.assertEqual(self.feed.drain(), [])
        self.panel.finish("本轮操作记录")
        self.assertIn("2 步需留意", self.panel.header.text())
        self.assertTrue(self.panel.steps.isHidden())
        self.panel.header.click()
        self.assertTrue(self.panel.steps.isVisible())
        self.assertFalse(self.panel.header.timer.isActive())

    def test_only_allowlisted_results_reach_live_view(self):
        for name, status, summary, expected in (
            ("list_config_files", "ok", "列表\n- C:/private/user/price.ini（5 字节）\n- token.ini（6 字节）", "price.ini"),
            ("read_file_field", "ok", "price.ini 里 item.price 的当前值是 120", "item.price  =  120"),
            ("read_sqlite_field", "ok", "items.price（rowid=123）当前值是 30", "items.price  =  30"),
            ("read_file_field", "ok", "price.ini 里 api_key 的当前值是 123", ""),
            ("read_file_field", "ok", "price.ini 里 name 的当前值是 hidden", ""),
            ("read_file_field", "invalid_input", "price.ini 里 price 的当前值是 123", ""),
            ("other", "ok", "price.ini 里 price 的当前值是 123", ""),
        ):
            key = uuid4()
            self.feed.on_tool_start({"name": name}, "secret", run_id=key)
            self.feed.on_tool_end(f"状态：{status}（结果）\n摘要：{summary}", run_id=key)
            events = self.feed.drain()
            self.assertEqual(events[-1].detail, expected)
            self.assertNotIn("private", repr(events))
            self.assertNotIn("secret", repr(events))

    def test_orbit_uses_relative_paths_and_deduplicates_the_current_turn(self):
        key = uuid4()
        self.feed.on_tool_start({"name": "list_config_files"}, "", run_id=key)
        paths = ("Data/商店.json", "data\\商店.json", r"C:\private\save.ini", "auth/token.json",
                 "../hidden.ini", "https://private/data.json", "Saves/hero.ini", "Data/items.json")
        lines = "".join(f"\n- {path}（123 字节）" for path in paths)
        self.feed.on_tool_end("状态：ok（成功）\n摘要：配置" + lines, run_id=key)
        events = self.feed.drain()
        self.assertNotIn("private", repr(events))
        self.assertNotIn("hidden", repr(events))
        self.assertNotIn("token", repr(events))
        self.panel.consume(events)
        rows = self.panel.orbit.frame(events[-1].at, 7, 90)
        self.assertEqual([path for _, ring in rows for path in ring],
                         ["Data/商店.json", "save.ini", "Saves/hero.ini", "Data/items.json"])
        self.panel.start()
        self.panel.consume(events[1:])  # 上一轮的迟到结果
        self.assertFalse(self.panel.orbit.frame(events[-1].at, 7, 90))

    def test_orbit_only_accepts_known_file_tools_and_structured_results(self):
        for tool, inputs, status, rows, expected in (
            ("inspect_game", {}, "ok", "安装目录里可编辑的文件：A/b.ini、A/c.ini", ("A/b.ini", "A/c.ini")),
            ("read_file_field", {"relative_path": "a/b.ini"}, "ok", "- other.ini", ("a/b.ini",)),
            ("inspect_asset_container", {"relative_path": "a.pak"}, "ok", "- a/b.lua", ("a.pak", "a/b.lua")),
            ("inspect_asset_container", {}, "invalid_input", "- a/b.lua", ()),
            ("unknown", {"relative_path": "a/b.ini"}, "ok", "- file.ini（99 字节）", ()),
        ):
            key = uuid4()
            self.feed.on_tool_start({"name": tool}, "", run_id=key, inputs=inputs)
            self.feed.on_tool_end(f"状态：{status}\n摘要：完成\n{rows}", run_id=key)
            self.assertEqual(tuple(path for e in self.feed.drain() for path in e.paths), expected)

    def test_orbit_accelerates_queues_and_returns_to_one_lane(self):
        orbit = PathOrbit()
        paths = tuple(f"items/{i}.ini" for i in range(16))
        orbit.add(paths[:1])
        self.assertEqual(orbit.frame(0, 7, 32), [(0, paths[:1])])
        orbit.add(paths[1:])

        def visible(t, limit=7):
            return [ring for _, ring in orbit.frame(t, limit, 32)]

        pairs = [paths[i:i + 2] for i in range(0, 16, 2)]
        self.assertEqual(visible(0.5), pairs[:7])
        self.assertEqual(visible(0.6, 2), pairs[:2])
        self.assertEqual(visible(0.7), pairs[:7])
        self.assertEqual(visible(7.5), pairs[7:])
        self.assertEqual(visible(15), pairs[:1])
        orbit.add(("new.ini",))
        self.assertEqual(visible(15.5), [pairs[0], ("new.ini",)])
        self.assertEqual(visible(23), pairs[1:2])

    def test_short_paths_form_a_closed_ring(self):
        from PySide6.QtGui import QFont
        from universal_modifier.ui.desktop.panels.live_analysis import _ring_text

        font = QFont("Consolas")
        font.setPixelSize(14)
        for paths in (("a.ini",), ("a.ini", "文件.json"), ("dir/" * 40 + "shop.json",)):
            glyphs, scale = _ring_text(font, paths, 820)
            positions = [offset for _, offset in glyphs]
            self.assertTrue(0 < scale <= 1.08)
            self.assertEqual({int(pos * 8) for pos in positions}, set(range(8)))
            self.assertTrue(all(0 <= pos < 1 for pos in positions))

    def test_slow_frames_reduce_load_without_losing_queued_paths(self):
        from universal_modifier.ui.desktop.panels.live_analysis import LiveAnalysis

        view = LiveAnalysis(self.panel, None)
        self.addCleanup(view.close)
        view.start("游戏")
        view.set_orbit_limit(7)
        paths = tuple(f"Data/{'a' * 70}{i}.ini" for i in range(7))
        self.panel.orbit.add(paths)
        self.assertEqual(len(view._rings(180, 0, 0)), 7)
        for _ in range(6):
            view._adjust_frame_budget(24, 7)
        self.assertEqual(len(view._rings(180, 0.2, 0.2)), 3)
        for _ in range(45):
            view._adjust_frame_budget(8, 3)
        self.assertEqual(len(view._rings(180, 0.9, 0.9)), 4)
        self.assertEqual([key[0][0] for key in view._labels], list(paths[:4]))
        view.start("新任务")
        self.assertFalse(view._reduced)
        self.assertEqual(len(view._rings(180, 1, 1)), 7)

    def test_live_orbits_reuse_glyphs_and_tick_only_dynamic_regions(self):
        from unittest.mock import patch
        from PySide6.QtCore import QPoint
        from universal_modifier.ui.desktop.panels.live_analysis import LiveAnalysis, _glyph

        view = LiveAnalysis(self.panel, None)
        self.addCleanup(view.close)
        view.resize(1120, 780)
        view.start("游戏")
        key = uuid4()
        self.feed.on_tool_start({"name": "list_config_files"}, "", run_id=key)
        lines = "".join(f"\n- Data/游戏配置/角色属性/配置列表{i}.json（5 字节）" for i in range(60))
        self.feed.on_tool_end("状态：ok\n摘要：文件" + lines, run_id=key)
        self.panel.consume(self.feed.drain())
        view.show()
        self.app.processEvents()
        self.assertGreater(len(view._labels), 1)
        self.assertGreater(_glyph.cache_info().hits, 0)
        misses = _glyph.cache_info().misses
        with patch.object(view, "update") as update:
            view._tick()
            dirty = update.call_args.args[0]
            self.assertTrue(dirty.contains(QPoint(240, 370)))
            self.assertFalse(dirty.contains(QPoint(820, 180)))
        view.grab()
        self.assertEqual(_glyph.cache_info().misses, misses)
        view.hide()
        self.assertFalse(view.timer.isActive())
        self.assertFalse(view._labels)

    def test_hidden_motion_cancel_and_fresh_turn(self):
        panel = self.panel
        self.assertTrue(panel.header.timer.isActive())
        panel.hide()
        self.assertFalse(panel.header.timer.isActive())
        panel.show()
        self.assertTrue(panel.header.timer.isActive())
        panel.set_motion(False)
        self.assertFalse(panel.header.timer.isActive())
        key = uuid4()
        self.feed.on_tool_start({"name": "read_asset_text"}, "", run_id=key,
                                inputs={"entry": "sk-private.json"})
        panel.consume(self.feed.drain())
        self.assertNotIn("private", panel.header.text())
        panel.set_motion(True)
        panel.header.click()
        self.assertFalse(panel.header.timer.isActive())
        panel.finish("已停止")
        self.assertIn("未确认", panel.steps.item(0).text())
        self.feed.on_tool_end("状态：ok（成功）", run_id=key)
        panel.consume(self.feed.drain())
        self.assertNotIn("完成", panel.steps.item(0).text())
        panel.start()
        self.assertEqual(panel.steps.count(), 0)
        panel.finish("本轮操作记录")
        self.assertTrue(panel.isHidden())
