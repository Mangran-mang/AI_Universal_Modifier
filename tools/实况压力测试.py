"""离线比较线程与常驻进程的实况绘制频率。只使用临时目录和模拟模型。"""

import os
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import monotonic, sleep
from uuid import uuid4

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langchain_core.messages import AIMessage, AIMessageChunk
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from universal_modifier.bootstrap.agent_container import build_game_agent_session
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings
from universal_modifier.ui.desktop.activity_feed import ActivityEvent
from universal_modifier.ui.desktop.async_runtime import AsyncTaskRunner
from universal_modifier.ui.desktop.backend_client import ProcessBackend
from universal_modifier.ui.desktop.panels.activity_panel import ActivityPanel
from universal_modifier.ui.desktop.panels.live_analysis import LiveAnalysis
from universal_modifier.ui.desktop.workers import AgentChatWorker


class ComputeModel:
    async def astream(self, *args, **kwargs):
        yield "messages", (AIMessageChunk(content="开始"), {})
        end = monotonic() + 3.5
        while monotonic() < end:
            sum(i * i for i in range(10000))
        yield "values", {"messages": [AIMessage(content="完成")]}


def offline_session(workspace, root):
    session = build_game_agent_session(workspace, root)
    session._agent_builder = lambda *_: ComputeModel()
    return session


class MeasuredView(LiveAnalysis):
    def paintEvent(self, event):
        self.ticks.append(monotonic())
        super().paintEvent(event)


def measure(app, session, runner):
    activity = ActivityPanel()
    activity.start()
    activity.hide()
    view = MeasuredView(activity, None)
    view.ticks = []
    view.resize(1120, 780)
    view.set_orbit_limit(7)
    view.start("离线压力测试")
    view.show()
    paths = tuple(f"Data/游戏配置/角色属性/存档目录/玩家信息/配置列表{i}.json" for i in range(60))
    activity.consume([
        ActivityEvent(uuid4(), monotonic(), title="查看配置文件列表", paths=paths if i == 9 else ())
        for i in range(10)
    ])
    app.processEvents()
    settings = ModelSettings.from_preset(MODEL_PRESETS[0])
    worker = AgentChatWorker(session, "模拟计算", settings, "offline", runner)
    worker.start()
    try:
        deadline = monotonic() + 15
        while not worker.drain_tokens():
            if not worker.isRunning() or monotonic() > deadline:
                raise RuntimeError("离线计算未启动")
            sleep(0.002)
        view.ticks.clear()
        loop = QEventLoop()
        QTimer.singleShot(3000, loop.quit)
        loop.exec()
        times = view.ticks
        if len(times) < 2:
            raise RuntimeError("未测到足够的绘制帧")
        intervals = sorted(1000 * (b - a) for a, b in zip(times, times[1:]))
        fps = len(intervals) / (times[-1] - times[0])
        print(f"{type(session).__name__}  缩放 {view.devicePixelRatioF():.0%}  {fps:.1f} FPS  "
              f"帧间隔中位数 {median(intervals):.1f} ms  P95 {intervals[int(len(intervals) * .95)]:.1f} ms")
    finally:
        worker.wait()
        view.close()
        activity.close()


def main():
    app = QApplication([])
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        game = root / "Demo"
        game.mkdir()
        workspace = GameWorkspace("Demo", None, game)
        runner = AsyncTaskRunner()
        backend = ProcessBackend(root, offline_session)
        try:
            session = backend.session(workspace)
            session.library("load", "", "")
            previous = sys.getswitchinterval()
            try:
                sys.setswitchinterval(0.001)  # 上一版桌面程序的线程调度参数
                measure(app, offline_session(workspace, root), runner)
            finally:
                sys.setswitchinterval(previous)
            measure(app, session, runner)
        finally:
            backend.shutdown()
            runner.shutdown()


if __name__ == "__main__":
    main()
