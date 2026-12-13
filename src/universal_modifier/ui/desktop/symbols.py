"""用 Qt 矢量绘制的界面图标，按屏幕像素密度生成位图。

所有图标共用 24 网格、1.7 线宽和圆角端点，保证同一套视觉重量。
颜色默认跟随当前主题，也允许调用方显式指定。
"""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from universal_modifier.infrastructure.config.paths import resource_path
from universal_modifier.ui.desktop.theme import active_palette


def application_icon() -> QIcon:
    """与打包程序共用同一份多尺寸图标。"""
    return QIcon(str(resource_path("assets", "app.ico")))


def symbol(name: str, size: int, color: str | None = None) -> QPixmap:
    """绘制指定名称的图标，返回按两倍像素密度生成的位图。"""
    if name == "app":
        return application_icon().pixmap(QSize(size, size), 2.0)
    palette = active_palette()
    stroke = color or palette.text_secondary
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24, size / 24)
    pen = QPen(
        QColor(stroke),
        1.7,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == "sidebar":
        painter.drawRoundedRect(QRectF(3, 4, 18, 16), 2.5, 2.5)
        painter.drawLine(QPointF(9, 4), QPointF(9, 20))
    elif name in ("previous", "next"):
        x, end = (15, 9) if name == "previous" else (9, 15)
        painter.drawLine(QPointF(x, 6), QPointF(end, 12))
        painter.drawLine(QPointF(end, 12), QPointF(x, 18))
    elif name == "trash":
        painter.drawLine(QPointF(4, 6), QPointF(20, 6))
        painter.drawLine(QPointF(9, 3), QPointF(15, 3))
        painter.drawRoundedRect(QRectF(6, 6, 12, 15), 2, 2)
        for x in (10, 14):
            painter.drawLine(QPointF(x, 10), QPointF(x, 17))
    elif name == "sliders":
        for y, x in ((8, 9), (16, 15)):
            painter.drawLine(QPointF(4.8, y), QPointF(x - 2.2, y))
            painter.drawEllipse(QPointF(x, y), 2.2, 2.2)
            painter.drawLine(QPointF(x + 2.2, y), QPointF(19.2, y))
    elif name == "library":
        for x in (3, 8):
            painter.drawRoundedRect(QRectF(x, 4, 3.5, 16), 1, 1)
        painter.save()
        painter.translate(13, 5)
        painter.rotate(-13)
        painter.drawRoundedRect(QRectF(0, 0, 4, 15), 1, 1)
        painter.restore()
    elif name == "game":
        painter.drawRoundedRect(QRectF(2.8, 6.5, 18.4, 11.5), 4.2, 4.2)
        painter.drawLine(QPointF(6, 12), QPointF(10.5, 12))
        painter.drawLine(QPointF(8.25, 9.75), QPointF(8.25, 14.25))
        painter.drawPoint(QPointF(15.2, 13.4))
        painter.drawPoint(QPointF(17.6, 10.8))
    elif name == "plus":
        painter.drawLine(QPointF(12, 5), QPointF(12, 19))
        painter.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "search":
        painter.drawEllipse(QPointF(10.5, 10.5), 6, 6)
        painter.drawLine(QPointF(15, 15), QPointF(19.5, 19.5))
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3, 7.5)
        path.lineTo(3, 18)
        path.lineTo(21, 18)
        path.lineTo(21, 8.5)
        path.lineTo(12.5, 8.5)
        path.lineTo(10, 5.5)
        path.lineTo(3, 5.5)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "process":
        painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 12), 2.5, 2.5)
        painter.drawLine(QPointF(8.5, 20), QPointF(15.5, 20))
        painter.drawLine(QPointF(12, 16.5), QPointF(12, 20))
    elif name == "send":
        path = QPainterPath()
        path.moveTo(4.5, 12)
        path.lineTo(19.5, 4.5)
        path.lineTo(14.5, 19.5)
        path.lineTo(11.5, 13.5)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "check":
        path = QPainterPath()
        path.moveTo(5, 12.5)
        path.lineTo(10, 17.5)
        path.lineTo(19, 6.5)
        painter.drawPath(path)
    elif name == "clock":
        painter.drawEllipse(QPointF(12, 12), 8.2, 8.2)
        painter.drawLine(QPointF(12, 7.5), QPointF(12, 12))
        painter.drawLine(QPointF(12, 12), QPointF(15.2, 14))
    elif name == "alert":
        path = QPainterPath()
        path.moveTo(12, 4.5)
        path.lineTo(20.5, 19)
        path.lineTo(3.5, 19)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(12, 10), QPointF(12, 14))
        painter.drawPoint(QPointF(12, 16.6))
    elif name == "lock":
        painter.drawRoundedRect(QRectF(5, 10.5, 14, 9.5), 2.5, 2.5)
        path = QPainterPath()
        path.moveTo(8, 10.5)
        path.lineTo(8, 8)
        path.arcTo(QRectF(8, 4.5, 8, 7), 180, 180)
        painter.drawPath(path)
    elif name == "unlock":
        painter.drawRoundedRect(QRectF(5, 10.5, 14, 9.5), 2.5, 2.5)
        path = QPainterPath()
        path.moveTo(8, 10.5)
        path.lineTo(8, 8)
        path.arcTo(QRectF(8, 4.5, 8, 7), 180, 150)
        painter.drawPath(path)
    elif name == "refresh":
        painter.drawArc(QRectF(4.5, 4.5, 15, 15), 40, 260)
        path = QPainterPath()
        path.moveTo(15.4, 2.9)
        path.lineTo(19.8, 5.4)
        path.lineTo(15.6, 8.4)
        painter.drawPath(path)
    elif name == "pencil":
        painter.drawLine(QPointF(4.5, 19.5), QPointF(9, 18.5))
        painter.drawLine(QPointF(9, 18.5), QPointF(19, 8.5))
        painter.drawLine(QPointF(19, 8.5), QPointF(15.5, 5))
        painter.drawLine(QPointF(15.5, 5), QPointF(5.5, 15))
        painter.drawLine(QPointF(5.5, 15), QPointF(4.5, 19.5))
    elif name == "chat":
        painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 12), 3.5, 3.5)
        path = QPainterPath()
        path.moveTo(8, 16.5)
        path.lineTo(8, 20)
        path.lineTo(12.5, 16.5)
        painter.drawPath(path)
    elif name == "wrench":
        painter.drawLine(QPointF(14.5, 6.5), QPointF(5.5, 15.5))
        painter.drawLine(QPointF(5.5, 15.5), QPointF(8.5, 18.5))
        painter.drawLine(QPointF(8.5, 18.5), QPointF(17.5, 9.5))
        painter.drawArc(QRectF(13.5, 3.5, 7, 7), 20, 250)
    elif name == "moon":
        path = QPainterPath()
        path.moveTo(19.5, 14.2)
        path.arcTo(QRectF(4, 4, 16, 16), 20, 250)
        path.arcTo(QRectF(9.5, 3, 14, 14), 215, 215)
        painter.drawPath(path)
    elif name == "sun":
        painter.drawEllipse(QPointF(12, 12), 4.2, 4.2)
        for angle in range(0, 360, 45):
            painter.save()
            painter.translate(12, 12)
            painter.rotate(angle)
            painter.drawLine(QPointF(0, 7.4), QPointF(0, 9.6))
            painter.restore()
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(12, 3.8)
        path.lineTo(19.5, 6.8)
        path.lineTo(19.5, 12)
        path.quadTo(19.5, 17.6, 12, 20.2)
        path.quadTo(4.5, 17.6, 4.5, 12)
        path.lineTo(4.5, 6.8)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "upload":
        painter.drawLine(QPointF(12, 15.5), QPointF(12, 4.8))
        path = QPainterPath()
        path.moveTo(7.5, 9)
        path.lineTo(12, 4.6)
        path.lineTo(16.5, 9)
        painter.drawPath(path)
        painter.drawLine(QPointF(5, 19.5), QPointF(19, 19.5))
    elif name == "download":
        painter.drawLine(QPointF(12, 4.8), QPointF(12, 15.2))
        path = QPainterPath()
        path.moveTo(7.5, 11)
        path.lineTo(12, 15.4)
        path.lineTo(16.5, 11)
        painter.drawPath(path)
        painter.drawLine(QPointF(5, 19.5), QPointF(19, 19.5))
    elif name == "more":
        for x in (6.5, 12, 17.5):
            painter.drawEllipse(QPointF(x, 12), 1.25, 1.25)
    elif name == "sparkle":
        path = QPainterPath()
        path.moveTo(12, 3.5)
        path.quadTo(12.6, 11.4, 20.5, 12)
        path.quadTo(12.6, 12.6, 12, 20.5)
        path.quadTo(11.4, 12.6, 3.5, 12)
        path.quadTo(11.4, 11.4, 12, 3.5)
        painter.drawPath(path)
    elif name == "power":
        painter.drawArc(QRectF(5, 5.5, 14, 14), -60, 300)
        painter.drawLine(QPointF(12, 3.5), QPointF(12, 11.5))
    painter.end()
    return pixmap
