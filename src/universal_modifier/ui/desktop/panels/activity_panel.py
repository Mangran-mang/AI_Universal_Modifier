"""对话区的实时操作时间线，动画只在可见且有任务时运行。"""

from math import cos, sin, tau
from time import monotonic

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QFrame, QListWidget, QListWidgetItem,
    QStyledItemDelegate, QVBoxLayout,
)

from universal_modifier.domain.models.tool_outcome import ToolStatus
from universal_modifier.ui.desktop.activity_feed import ActivityEvent
from universal_modifier.ui.desktop.path_orbit import PathOrbit
from universal_modifier.ui.desktop.symbols import symbol
from universal_modifier.ui.desktop.theme import FRAME_INTERVAL_MS, active_palette


_RESULTS = {
    ToolStatus.OK: ("完成", "success"),
    ToolStatus.NEED_OBSERVATION: ("待观察", "warning"),
    ToolStatus.AMBIGUOUS: ("待核对", "warning"),
    ToolStatus.NO_PERSISTENT_RULE: ("不可复用", "warning"),
    ToolStatus.STALE_CONTEXT: ("状态已变", "warning"),
    ToolStatus.UNSUPPORTED: ("不支持", "warning"),
    ToolStatus.INVALID_INPUT: ("参数无效", "warning"),
    ToolStatus.BUDGET_EXCEEDED: ("达到上限", "warning"),
    ToolStatus.WRITE_FAILED: ("未写入", "danger"),
    ToolStatus.INTERNAL_ERROR: ("出错", "danger"),
    None: ("已返回", "text_secondary"),
}
_ROW_HEIGHT = 27
_DATA = Qt.ItemDataRole.UserRole
_ALIGN = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft


class ActivityHeader(QAbstractButton):
    """环形光点和波形仅表达忙碌状态，不模拟完成百分比。"""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(40)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("展开或收起本轮操作记录")
        self.count = 0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(FRAME_INTERVAL_MS)
        self.timer.timeout.connect(self.update)
        self.refresh_icon()

    def refresh_icon(self):
        self._star = symbol("sparkle", 13, active_palette().accent_hover)
        self.update()

    def paintEvent(self, event):
        p = active_palette()
        accent = QColor(p.accent_hover if p.name == "dark" else p.accent)
        width = self.width()
        moving = self.timer.isActive()
        phase = monotonic() * 5.1 if moving else 0
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, width, 0)
        gradient.setColorAt(0, QColor(p.accent_soft))
        gradient.setColorAt(1, QColor(p.surface_hover if self.underMouse() else p.surface))
        painter.setBrush(gradient)
        painter.setPen(QColor(p.accent if self.hasFocus() else p.accent_border))
        painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, 39), 10, 10)
        if moving:
            # 光晕来回移动，没有起止刻度，避免被误认为进度条。
            glow = QRadialGradient(width * (0.5 + 0.47 * sin(phase / 3)), 38, width * 0.31)
            tint = QColor(accent)
            tint.setAlpha(35 if p.name == "dark" else 21)
            glow.setColorAt(0, tint)
            tint.setAlpha(0)
            glow.setColorAt(1, tint)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawRoundedRect(QRectF(1, 1, width - 2, 38), 9, 9)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(p.accent_border), 1.3))
        painter.drawEllipse(QPointF(22, 20), 11, 11)
        painter.drawPixmap(16, 14, self._star)
        if moving:
            painter.setPen(QPen(accent, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(QRectF(11, 9, 22, 22), int(-phase * 5760 / tau), 1050)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(22 + 11 * cos(phase), 20 + 11 * sin(phase)), 1.7, 1.7)

        right = width - 34
        if self.count:
            painter.setPen(QPen(QColor(p.text_secondary), 1.5))
            sign = -1 if self.isChecked() else 1
            painter.drawLine(QPointF(width - 23, 20 - sign * 2), QPointF(width - 18, 20 + sign * 2))
            painter.drawLine(QPointF(width - 18, 20 + sign * 2), QPointF(width - 13, 20 - sign * 2))
            font = self.font()
            font.setPixelSize(12)
            painter.setFont(font)
            right -= 55
            painter.drawText(QRectF(right, 0, 55, 40), Qt.AlignmentFlag.AlignCenter, f"{self.count} 步")
        if moving and width > 340:
            for i in range(18):
                h = 1 + (4 + 3 * sin(phase * 2 - i * 0.8)) * sin(i * 3.14 / 17)
                color = QColor(accent)
                color.setAlphaF(0.45 + 0.45 * h / 8)
                painter.setPen(QPen(color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                x = right - 76 + i * 4
                painter.drawLine(QPointF(x, 20 - h), QPointF(x, 20 + h))
            right -= 88
        font = self.font()
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(p.text))
        area = QRectF(44, 0, max(0, right - 44), 40)
        text = painter.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(area.width()))
        painter.drawText(area, _ALIGN, text)
        painter.end()


class StepDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        palette = active_palette()
        title, status, tone, duration = index.data(_DATA)
        color = QColor(getattr(palette, tone))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(option.rect.topLeft())
        width = option.rect.width()
        painter.setPen(QPen(QColor(palette.border_strong), 1))
        painter.drawLine(22, 0, 22, 8)
        if index.row() + 1 < index.model().rowCount():
            painter.drawLine(22, 19, 22, _ROW_HEIGHT)
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(22, 13.5), 3.5, 3.5)
        font = option.font
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor(palette.text_secondary))
        text = painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, max(0, width - 178))
        painter.drawText(QRectF(44, 0, max(0, width - 178), _ROW_HEIGHT), _ALIGN, text)
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        painter.drawText(QRectF(width - 76, 0, 64, _ROW_HEIGHT), right, duration)
        painter.setPen(color)
        painter.drawText(QRectF(width - 131, 0, 55, _ROW_HEIGHT), right, status)
        painter.restore()


class ActivityPanel(QFrame):
    changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.header = ActivityHeader()
        self.header.setChecked(True)
        self.header.toggled.connect(self._sync)
        layout.addWidget(self.header)
        self.steps = QListWidget()
        self.steps.setObjectName("ActivitySteps")
        self.steps.setAccessibleName("本轮工具操作记录")
        self.steps.setFrameShape(QFrame.Shape.NoFrame)
        self.steps.setItemDelegate(StepDelegate(self.steps))
        self.steps.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.steps.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.steps.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.steps)
        self.orbit = PathOrbit()
        self._running = {}
        self._busy = False
        self._expanded = True
        self._motion = True
        self._override = ""
        self.hide()

    def start(self):
        self.orbit = PathOrbit()
        self.steps.clear()
        self._running.clear()
        self._override = ""
        self._busy = True
        self.header.setChecked(self._expanded)
        self.show()
        self._sync()

    def set_motion(self, enabled: bool):
        self._motion = enabled
        self._sync()

    def set_notice(self, text: str):
        self._override = text
        self._sync()

    def consume(self, events: list[ActivityEvent]):
        if not self._busy or not events:
            return
        for event in events:
            if event.title:
                item = QListWidgetItem()
                item.setSizeHint(QSize(0, _ROW_HEIGHT))
                self._set_step(item, event.title, "进行中", "accent", "")
                self.steps.addItem(item)
                self._running[event.run_id] = (event, item)
            else:
                pending = self._running.pop(event.run_id, None)
                if pending is None:
                    continue
                start, item = pending
                elapsed = event.at - start.at
                duration = f"{elapsed:.1f} 秒" if elapsed >= 1 else f"{elapsed * 1000:.0f} ms"
                self._set_step(item, start.title, *_RESULTS[event.status], duration)
                item.setData(_DATA + 1, event.detail)
                if event.detail:
                    item.setToolTip(item.text() + "\n" + event.detail)
            self.orbit.add(event.paths)
        self._sync()
        self.steps.scrollToBottom()

    @staticmethod
    def _set_step(item, title, status, tone, duration):
        item.setData(_DATA, (title, status, tone, duration))
        item.setText(f"{title}   {status}   {duration}")
        item.setToolTip(item.text())

    def record(self, index: int) -> tuple[str, str, str, str, str]:
        item = self.steps.item(index)
        return (*item.data(_DATA), item.data(_DATA + 1) or "")

    def finish(self, outcome: str):
        if not self._busy:
            return
        self._busy = False
        self._expanded = self.header.isChecked()
        for start, item in self._running.values():
            self._set_step(item, start.title, "未确认", "warning", "")
        self._running.clear()
        attention = sum(
            self.steps.item(i).data(_DATA)[2] in ("danger", "warning")
            for i in range(self.steps.count())
        )
        self._override = f"{outcome}  ·  {attention} 步需留意" if attention else outcome
        self.header.setChecked(False)
        self.setVisible(bool(self.steps.count()))
        self._sync()

    def _sync(self):
        count = self.steps.count()
        expanded = self.header.isChecked()
        self.header.count = count
        self.header.setEnabled(bool(count))
        title = self._override
        if not title and self._running:
            title = "正在" + next(reversed(self._running.values()))[0].title
        self.header.setText(title or ("正在整理结果" if count else "AI 正在分析"))
        self.header.setAccessibleName(f"{self.header.text()}，共 {count} 步")
        self.steps.setFixedHeight(min(count, 3) * _ROW_HEIGHT)
        self.steps.setVisible(expanded and bool(count))
        animate = self._busy and expanded and self._motion and self.isVisible()
        if animate and not self.header.timer.isActive():
            self.header.timer.start()
        elif not animate:
            self.header.timer.stop()
        self.header.update()
        self.changed.emit()

    def hideEvent(self, event):
        self.header.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._sync()
