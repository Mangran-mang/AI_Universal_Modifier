"""聊天区的透明分析实况。只读本轮操作列表，不触发工具或额外模型请求。"""

from bisect import bisect_left
from functools import lru_cache
from math import ceil, cos, hypot, sin, tau
from time import monotonic

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QActionGroup, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker,
    QPen, QPixmap, QRadialGradient, QRegion, QShortcut, QTransform,
)
from PySide6.QtWidgets import QMenu, QPushButton, QWidget

from universal_modifier.infrastructure.config.theme_store import DEFAULT_ORBIT_LIMIT, MAX_ORBIT_LIMIT
from universal_modifier.ui.desktop.panels.activity_panel import ActivityPanel
from universal_modifier.ui.desktop.path_orbit import PathOrbit
from universal_modifier.ui.desktop.theme import FRAME_INTERVAL_MS, active_palette, live_palette

_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
_CONTEXT = {
    "检查游戏状态": "确认游戏是否正在运行",
    "检查游戏支持情况": "核对本地支持条件",
    "查阅历史经验": "查找同类任务的历史记录",
    "查询公开游戏资料": "公开资料仅作线索，尚需核对",
    "查看游戏目录与存档位置": "识别引擎与可能的存档位置",
    "评估可用方案": "对照当前游戏的支持情况",
    "查看配置文件列表": "查找可读取的配置文件",
    "查找存档字段": "匹配游戏画面上的数值",
    "读取文件字段": "核对存档中的当前值",
    "读取数据库字段": "核对数据库中的当前值",
    "预览文件改动": "比较修改前后的值，预览不会写入文件",
    "预览数据库改动": "比较修改前后的值，预览不会写入数据库",
}
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def _text(p, rect, text, size=13, color=None, align=_LEFT, *, bold=False, mono=False):
    font = QFont("Consolas" if mono else "Microsoft YaHei UI")
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color or active_palette().text))
    visible = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(rect.width())))
    p.drawText(rect, align, visible)


def _halo(p, x, y, radius, color, strength):
    gradient = QRadialGradient(x, y, radius)
    tint = QColor(color)
    tint.setAlpha(strength)
    gradient.setColorAt(0, tint)
    tint.setAlpha(0)
    gradient.setColorAt(1, tint)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawRect(QRectF(x - radius, y - radius, radius * 2, radius * 2))


def _orb(p, center, radius, t, pulse, rings, *, reduced=False):
    """以局部坐标绘制旋转点阵球与事件脉冲。"""
    live = live_palette()
    p.save()
    p.translate(center)
    p.scale(radius / 150, radius / 150)
    p.setOpacity(0.53 if len(rings) <= 2 else 0.24)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for r, speed, span, tint in (
        (141, 102, 42, live.signal), (130, -144, 25, live.orbit), (111, 76, 68, live.points[2]),
    ):
        rect = QRectF(-r, -r, r * 2, r * 2)
        p.setPen(QPen(QColor(tint), 1.7))
        for offset in (0, 180):
            p.drawArc(rect, int((offset + t * speed) * 16), span * 16)
    if pulse > 0:
        p.setPen(QPen(QColor(92, 234, 255, int(172 * pulse)), 2))
        r = 150 - pulse * 72
        p.drawEllipse(QPointF(), r, r)
    p.save()
    p.rotate(-t * 24)
    for i in range(72):
        p.setPen(QPen(QColor(live.signal if i % 6 == 0 else live.ticks), 1.4))
        p.drawLine(0, 119, 0, 126 if i % 6 == 0 else 122)
        p.rotate(5)
    p.restore()

    p.restore()
    _draw_rings(p, center, rings, front=False)
    p.save()
    p.translate(center)
    p.scale(radius / 150, radius / 150)
    # 球面点依据深度分组，一批绘制，避免逐点切换画笔。
    layers = [[] for _ in live.points]
    p.rotate(-21)
    for row in range(-10, 11):
        lat = row * 0.14
        cl, sl = cos(lat), sin(lat)
        count = round((28 if reduced else 52) * cl)
        for i in range(count):
            angle = tau * i / count + t * 1.55 + lat * 0.28
            r = 84 + 3 * sin(angle * 4 + 3 * t + lat * 5)
            x, y, z = r * cl * cos(angle), r * sl, r * cl * sin(angle)
            depth = min(3, max(0, int(2 + (z * 0.94 - y * 0.34) / 43)))
            layers[depth].append(QPointF(x, y * 0.94 + z * 0.34))
    for index, tint in enumerate(live.points):
        # 远处的小点采用方形笔帽，近处亮点保留圆形轮廓。
        cap = Qt.PenCapStyle.RoundCap if index == 3 else Qt.PenCapStyle.SquareCap
        p.setPen(QPen(QColor(tint), 1.24 + index * 0.48, Qt.PenStyle.SolidLine, cap))
        p.drawPoints(layers[index])

    _halo(p, 0, 0, 39 + 6 * sin(5 * t), live.signal, 156)
    _halo(p, 0, 0, 17, "#ffffff", 230)
    p.restore()


# 按椭圆弧长排版。若用等角度，左右两端的字会挤在一起。
_ASPECT = 0.42
_SAMPLES = 1024
_TILTS = (-19, 38, -73, 79, 9, -46, 60, -32, 24, -60, 94, -5)


def _arc_lengths():
    lengths = [0.0]
    for i in range(_SAMPLES):
        angle = (i + 0.5) * tau / _SAMPLES
        lengths.append(lengths[-1] + hypot(cos(angle), _ASPECT * sin(angle)) * tau / _SAMPLES)
    return lengths


_LENGTHS = _arc_lengths()


def _orbit_poses():
    """等弧长采样位置和单位切线，所有轨道共享，避免逐帧逐字求解。"""
    poses = []
    for step in range(4096):
        length = step * _LENGTHS[-1] / 4096
        i = max(1, bisect_left(_LENGTHS, length))
        mix = (length - _LENGTHS[i - 1]) / (_LENGTHS[i] - _LENGTHS[i - 1])
        a = (i - 1 + mix) * tau / _SAMPLES
        x, y = sin(a), cos(a)
        norm = hypot(y, _ASPECT * x)
        poses.append((x, _ASPECT * y, y / norm, -_ASPECT * x / norm))
    return poses


_POSES = _orbit_poses()


def _ring_text(font, paths, perimeter):
    """多条路径首尾相接。单条或末圈较短时重复填满余下的弧长。"""
    metrics = QFontMetricsF(font)
    separator = " • "
    labels = [metrics.elidedText(path, Qt.TextElideMode.ElideLeft,
                                 max(1, int(perimeter - metrics.horizontalAdvance(separator)))) + separator
              for path in paths]
    text = "".join(labels)
    width = metrics.horizontalAdvance(text)
    i = 0
    while width < perimeter:
        label = labels[i % len(labels)]
        step = metrics.horizontalAdvance(label)
        if width + step > perimeter and width >= 0.78 * perimeter:
            break
        text += label
        width += step
        i += 1
    widths = [metrics.horizontalAdvance(c) for c in text]
    scale = perimeter / sum(widths)
    glyphs = []
    offset = 0
    for char, advance in zip(text, widths):
        if not char.isspace():
            glyphs.append((_glyph(font, char, advance), (offset + advance / 2) * scale / perimeter))
        offset += advance
    return glyphs, min(1.08, scale)


@lru_cache(maxsize=512)
def _glyph(font, char, advance):
    """相同字号的轨道共用矢量轮廓，路径切换时只为新字符排版。"""
    size = font.pixelSize()
    glyph = QPainterPath()
    glyph.addText(QPointF(-advance / 2, size * 0.33), font, char)
    return glyph


@lru_cache(maxsize=8)
def _front_band(rx, size):
    path = QPainterPath()
    ry = rx * _ASPECT
    path.arcMoveTo(QRectF(-rx, -ry, rx * 2, ry * 2), 0)
    path.arcTo(QRectF(-rx, -ry, rx * 2, ry * 2), 0, -180)
    return QPainterPathStroker(QPen(Qt.GlobalColor.black, size * 1.25)).createStroke(path)


def _draw_rings(p, center, rings, *, front):
    """背面先画，球体遮住远侧文字，最后画近侧的半圈。"""
    p.save()
    p.translate(center)
    p.setPen(Qt.PenStyle.NoPen)
    for rx, tilt, color, size, glyphs, scale, phase, opacity in reversed(rings):
        p.save()
        p.rotate(tilt)
        p.setOpacity(opacity if front else opacity * (0.62 if len(rings) <= 2 else 0.4))
        if front:
            ink = QColor(live_palette().glass[1])
            ink.setAlpha(196)
            p.fillPath(_front_band(rx, size), ink)
        base = p.worldTransform()
        p.setBrush(color)
        if opacity < 0.6 and p.device().devicePixelRatioF() >= 1.5:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for glyph, fraction in glyphs:
            pos = (fraction - phase) % 1
            if (pos < 0.25 or pos >= 0.75) != front:
                continue
            x, y, c, s = _POSES[int(pos * len(_POSES)) % len(_POSES)]
            transform = QTransform(c * scale, s * scale, -s, c, rx * x, rx * y)
            p.setWorldTransform(transform * base)
            p.drawPath(glyph)
        p.restore()
    p.restore()


class LiveAnalysis(QWidget):
    minimized = Signal()
    orbit_limit_changed = Signal(int)

    def __init__(self, activity: ActivityPanel, parent: QWidget):
        super().__init__(parent)
        self.activity = activity
        self.setAccessibleName("AI 分析实况")
        self._start = self._last_event = monotonic()
        self._live = False
        self._offset = 0
        self._capacity = 1
        self._elapsed = 0.0
        self._game = ""
        self._motion = True
        self._backdrop = QPixmap()
        self._glass = QPixmap()
        self._cache_key = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(FRAME_INTERVAL_MS)
        self.timer.timeout.connect(self._tick)
        self._labels = {}
        self.orbit_button = QPushButton(self)
        self.orbit_button.setObjectName("LiveDismiss")
        self.orbit_button.setFixedSize(106, 30)
        self.orbit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.orbit_button.setToolTip("根据新路径的到达速度自动增减轨道，点击调整上限")
        menu = QMenu(self.orbit_button)
        self.orbit_button.setMenu(menu)
        group = QActionGroup(menu)
        for n in range(1, MAX_ORBIT_LIMIT + 1):
            action = menu.addAction(f"{n} 条" + ("  ·  默认" if n == DEFAULT_ORBIT_LIMIT else ""))
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked, value=n: self._choose_limit(value))
        self.set_orbit_limit(DEFAULT_ORBIT_LIMIT)
        self.dismiss = QPushButton("收起", self)
        self.dismiss.setFixedSize(64, 30)
        self.dismiss.setToolTip("收起分析实况  Esc")
        self.dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss.setObjectName("LiveDismiss")
        self.dismiss.clicked.connect(self.minimized)
        self.escape = QShortcut("Esc", self)
        self.escape.activated.connect(self.minimized)
        activity.changed.connect(self._changed)
        self.hide()

    def _tick(self):
        """定时器只刷新动态区域。步骤、滚动、尺寸或主题变化仍完整重绘。"""
        w, h = self.width(), self.height()
        center, radius, top, bottom, left = self._layout(w, h)
        margin = ceil(radius + 20)
        area = QRegion(QRectF(center.x() - margin, center.y() - margin,
                              2 * margin, 2 * margin).toAlignedRect())
        area |= QRegion(10, 14, 32, 32)
        area |= QRegion(w - (307 if w >= 410 else 191), 12, 90, 36)
        area |= QRegion(34, bottom + 25, w - 68, h - bottom - 43)
        area |= QRegion(left, top + 35, 28 if self.activity.steps.count() else 220, bottom - top - 35)
        self.update(area)

    def _reset_frame_budget(self):
        self._lane_budget = MAX_ORBIT_LIMIT
        self._reduced = False
        self._slow_frames = self._fast_frames = 0

    def _adjust_frame_budget(self, elapsed_ms, lanes):
        """连续超时才降负载，留足余量再渐进恢复。未播完的路径由 PathOrbit 排队。"""
        slow = elapsed_ms > FRAME_INTERVAL_MS
        fast = elapsed_ms < FRAME_INTERVAL_MS * 0.7
        self._slow_frames = self._slow_frames + 1 if slow else 0
        self._fast_frames = self._fast_frames + 1 if fast else 0
        if self._slow_frames >= 3:
            self._slow_frames = 0
            if not self._reduced:
                self._reduced = True
            elif lanes > 1:
                self._lane_budget = max(1, lanes // 2)
        elif self._fast_frames >= 45:
            self._fast_frames = 0
            if self._lane_budget < self._orbit_limit:
                self._lane_budget += 1
            else:
                self._reduced = False

    def _choose_limit(self, value: int):
        if value != self._orbit_limit:
            self.set_orbit_limit(value)
            self.orbit_limit_changed.emit(value)

    def set_orbit_limit(self, value: int):
        self._reset_frame_budget()
        self._orbit_limit = min(MAX_ORBIT_LIMIT, max(1, value))
        self.orbit_button.setText(f"轨道上限  {self._orbit_limit}  ")
        self.orbit_button.menu().actions()[self._orbit_limit - 1].setChecked(True)
        self.update()

    def set_motion(self, enabled: bool):
        self._motion = enabled
        self.timer.setInterval(FRAME_INTERVAL_MS if enabled else 1000)
        self.update()

    def capture_backdrop(self, transcript: QWidget):
        """只在展开时从聊天区采样模糊底图，避免每帧重新合成聊天记录。"""
        self._backdrop = transcript.grab().scaled(
            max(1, transcript.width() // 18), max(1, transcript.height() // 18),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
        self._cache_key = None

    def release_backdrop(self):
        self._glass = QPixmap()
        self._backdrop = QPixmap()
        self._cache_key = None

    def start(self, game: str):
        self._reset_frame_budget()
        self._game = game
        self._labels.clear()
        self._start = self._last_event = monotonic()
        self._offset = 0
        self._live = True

    def finish(self):
        if self._live:
            self._elapsed = monotonic() - self._start
        self._live = False
        self.timer.stop()

    def _changed(self):
        self._last_event = monotonic()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self._live:
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        self._glass = QPixmap()
        self._labels.clear()
        self._cache_key = None
        super().hideEvent(event)

    def resizeEvent(self, event):
        self.orbit_button.setVisible(self.width() >= 410)
        self.orbit_button.move(self.width() - 198, 15)
        self.dismiss.move(self.width() - 82, 15)
        super().resizeEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            limit = max(0, self.activity.steps.count() - self._capacity)
            self._offset = min(limit, max(0, self._offset + (1 if delta > 0 else -1)))
            self.update()
        event.accept()

    def _cache_background(self, center, radius):
        w, h = self.width(), self.height()
        palette, live = active_palette(), live_palette()
        dpr = self.devicePixelRatioF()
        key = (w, h, dpr, palette.name)
        if key == self._cache_key:
            return
        self._cache_key = key
        self._glass = QPixmap(ceil(w * dpr), ceil(h * dpr))
        self._glass.setDevicePixelRatio(dpr)
        self._glass.fill(QColor(palette.surface))
        p = QPainter(self._glass)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(1, 1, w - 2, h - 2)
        path = QPainterPath()
        path.addRoundedRect(frame, 18, 18)
        p.setClipPath(path)
        if not self._backdrop.isNull():
            p.drawPixmap(self.rect(), self._backdrop)
        bg = QLinearGradient(0, 0, w, h)
        for pos, shade, alpha in zip((0, 0.55, 1), live.glass, (231, 219, 232)):
            tint = QColor(shade)
            tint.setAlpha(alpha)
            bg.setColorAt(pos, tint)
        p.fillPath(path, bg)
        grid = QColor(live.grid)
        grid.setAlpha(16)
        p.setPen(grid)
        for i in range(0, w, 32):
            p.drawLine(i, 0, i, h)
        for i in range(0, h, 32):
            p.drawLine(0, i, w, i)
        _halo(p, 105, 0, 280, "#649eff", 40)
        _halo(p, w, h, 260, "#8862ef", 42)
        p.setPen(QPen(QColor(palette.accent_border), 1))
        p.drawLine(18, 60, w - 18, 60)
        p.save()
        p.translate(center)
        p.scale(radius / 150, radius / 150)
        _halo(p, -28, -18, 170, "#348cff", 82)
        _halo(p, 34, 39, 120, "#8c49ff", 78)
        p.setPen(QPen(QColor(110, 175, 255, 55), 0.9))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for r in (141, 130, 111):
            p.drawEllipse(QPointF(), r, r)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(palette.accent_border), 1.6))
        p.drawPath(path)
        p.end()

    def _layout(self, w, h):
        compact = w < 660 and h >= 475
        bottom = h - (94 if h >= 380 else 72)
        top = 65
        if compact:
            r = min(100, (bottom - top) * 0.25)
            center = QPointF(w / 2, top + r + 6)
            top += int(2 * r + 15)
            left = 19
        else:
            left = int(w * 0.43) if w >= 660 else int(w * 0.34)
            r = max(24, min((left - 26) * 0.46, (bottom - top - 24) * 0.46))
            center = QPointF(left / 2, (top + bottom) / 2)
        return center, r, top, bottom, left

    def paintEvent(self, event):
        now = monotonic()
        t = now - self._start if self._live else self._elapsed
        moving = self._live and self._motion
        pulse = max(0, 1 - (now - self._last_event) * 2.3) if moving else 0
        w, h = self.width(), self.height()
        center, r, top, bottom, left = self._layout(w, h)
        self._cache_background(center, r)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.drawPixmap(0, 0, self._glass)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        live_color = live_palette().signal if self._live else live_palette().orbit
        _halo(p, 26, 30, 10 + (sin(t * 3) * 3 if moving else 0), live_color, 160)
        p.setBrush(QColor(live_color))
        p.drawEllipse(QPointF(26, 30), 3.5, 3.5)
        _text(p, QRectF(42, 12, 114, 36), "AI 分析实况" if self._live else "AI 实况回顾", 16, bold=True)
        clock_x = w - (307 if w >= 410 else 191)
        if clock_x > 210:
            _text(p, QRectF(156, 12, clock_x - 156, 36), self._game, 14, active_palette().text_secondary)
        seconds = int(t)
        _text(p, QRectF(clock_x, 12, 90, 36), f"{seconds // 60:02}:{seconds % 60:02}",
              19, live_color, _RIGHT, mono=True)

        rings = self._rings(r, now if moving else self._last_event, t if moving else 0)
        _orb(p, center, r, t if moving else 0, pulse, rings, reduced=moving and self._reduced)
        _draw_rings(p, center, rings, front=True)
        self._draw_records(p, left, top, w - left - 20, bottom - top, t if moving else 0, event.region())
        self._draw_summary(p, w, h, bottom, now)
        p.end()
        if moving:
            self._adjust_frame_budget((monotonic() - now) * 1000, len(rings))

    def _rings(self, radius, now, t):
        size = min(16, max(11, round(radius * 0.078)))
        font = QFont("Consolas")
        font.setPixelSize(size)
        font.setBold(True)
        live = live_palette()
        capacity = max(1, int((radius - 42) / 14))
        rx = radius * 0.96
        perimeter = rx * _LENGTHS[-1]
        columns = int(perimeter / QFontMetricsF(font).horizontalAdvance("0") * 0.96)
        limit = min(capacity, self._orbit_limit)
        if self._motion and self._live:
            limit = min(limit, self._lane_budget)
        rows = self.activity.orbit.frame(now, limit, columns)
        if not rows:
            rows = [(0, (self.activity.header.text().partition("  ·  ")[0],))]
        labels, rings = {}, []
        for lane, paths in rows:
            key = (paths, size, perimeter)
            glyphs, scale = labels[key] = self._labels.get(key) or _ring_text(font, paths, perimeter)
            color = QColor(live.signal if lane % 2 == 0 else live.orbit)
            phase = t / PathOrbit.PERIOD + lane * 0.19
            opacity = 1.0 if lane == rows[0][0] else max(0.36, 1.14 - len(rows) * 0.12)
            tilt = _TILTS[lane] + 5 * sin(t * 0.56 + lane * 1.6)
            rings.append((rx, tilt, color, size, glyphs, scale, phase, opacity))
        self._labels = labels
        return rings

    def _draw_records(self, p, x, y, width, height, t, dirty):
        count = self.activity.steps.count()
        self._capacity = max(1, int((height - 38) / 57))
        self._offset = min(self._offset, max(0, count - self._capacity))
        end = count - self._offset
        start = max(0, end - self._capacity)
        _text(p, QRectF(x, y, 88, 32), "操作轨迹", 14, live_palette().signal, bold=True)
        index = f"{start + 1:02} – {end:02}  /  {count:02}" if count else "00"
        if count > self._capacity and width >= 290:
            index = "滚轮回看    " + index
        _text(p, QRectF(x + 84, y, width - 84, 32), index, 12, active_palette().text_secondary, _RIGHT)
        y += 35
        if not count:
            _text(p, QRectF(x, y, width, 30), "等待首次工具调用" + "·" * (1 + int(t * 2) % 3), 14)
            if height > 102:
                _text(p, QRectF(x, y + 29, width, 23), "收到文件或数值后将在这里显示", 12, active_palette().text_secondary)
            return
        row_h = min(76, (height - 37) / (end - start))
        for i in range(start, end):
            title, status, tone, duration, detail = self.activity.record(i)
            label, _, filename = title.partition("  ·  ")
            tint = getattr(active_palette(), tone, active_palette().text_secondary)
            if i == count - 1 and self._live:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(104, 114, 230, 30))
                p.drawRoundedRect(QRectF(x, y, width, row_h - 4), 9, 9)
            if i + 1 < end:
                p.setPen(QPen(QColor(active_palette().accent_border), 1))
                p.drawLine(QPointF(x + 14, y + 24), QPointF(x + 14, y + row_h + 8))
            p.setPen(Qt.PenStyle.NoPen)
            if tone == "accent":
                _halo(p, x + 14, y + 16, 10 + 2 * sin(t * 4), tint, 170)
            p.setBrush(QColor(tint))
            p.drawEllipse(QPointF(x + 14, y + 16), 3.6, 3.6)
            if not dirty.intersects(QRect(x + 28, int(y), max(1, width - 28), ceil(row_h) + 1)):
                y += row_h
                continue
            _text(p, QRectF(x + 28, y + 2, width - 108, 28), label, 14, bold=True)
            _text(p, QRectF(x + width - 76, y + 2, 65, 28), status, 12, tint, _RIGHT)
            if row_h > 44:
                info = "   /   ".join(part for part in (filename, detail) if part)
                if not info:
                    info = _CONTEXT.get(label, f"STEP  {i + 1:02}")
                show_time = width > 345 and bool(duration)
                _text(p, QRectF(x + 28, y + 27, width - (117 if show_time else 40), 23),
                      info, 13, live_palette().signal if detail else active_palette().text_secondary, mono=True)
                if show_time:
                    _text(p, QRectF(x + width - 79, y + 27, 68, 23), duration, 12, active_palette().text_secondary, _RIGHT)
            y += row_h

    def _draw_summary(self, p, w, h, top, now):
        p.setPen(QColor(active_palette().accent_border))
        fill = QColor(active_palette().surface)
        fill.setAlpha(184)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(17, top, w - 34, h - top - 14), 11, 11)
        count = self.activity.steps.count()
        title = self.activity.header.text()
        explanation = _CONTEXT.get(title.removeprefix("正在").split("  ·  ")[0])
        if not count and self._live and title == "AI 正在分析":
            title = "正在分析本轮请求，尚未收到工具结果。"
        elif count and explanation:
            title = f"{title}。{explanation}。"
        elif count and title == "正在整理结果":
            action, status, _, _, detail = self.activity.record(count - 1)
            label = action.split("  ·  ")[0]
            if status != "完成":
                title = f"{label} · {status}。还不能确认这一项的结果。"
            elif label == "查看配置文件列表" and detail:
                title = "发现可读配置文件。仅凭文件名还不能确定哪个字段对应目标。"
            elif label in ("读取文件字段", "读取数据库字段") and detail:
                title = f"读到 {detail}。需要与游戏画面上的数值核对。"
            elif label == "查找存档字段" and detail:
                title = f"{detail}。同值字段仍需核对。"
            elif label.startswith("预览"):
                title = detail or "改动预览已就绪。预览不会改动游戏数据。"
            else:
                title = f"{label}已完成，正在整理工具结果。"
        _text(p, QRectF(34, top + 5, w - 68, 23), "分析摘要", 12, live_palette().orbit, bold=True)
        if self._live and self._motion:
            n = max(1, int((now - self._last_event) * 54))
            title = title[:n] + (" ▏" if int(now * 2) % 2 == 0 else "")
        _text(p, QRectF(34, top + 25, w - 68, h - top - 43), title, 15, active_palette().text)
