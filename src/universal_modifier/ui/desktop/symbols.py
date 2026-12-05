"""Scalable toolbar symbols drawn with Qt at the display's pixel density."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap


def symbol(name: str, size: int, color: str = "#50535a") -> QPixmap:
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24, size / 24)
    pen = QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    if name == "app":
        gradient = QLinearGradient(4, 0, 18, 24)
        gradient.setColorAt(0, QColor("#53adff"))
        gradient.setColorAt(1, QColor("#0062d9"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QRectF(0.4, 0.4, 23.2, 23.2), 6, 6)
        pen.setColor(QColor("white"))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
    if name in ("app", "sliders"):
        for y, x in ((8, 9), (16, 15)):
            painter.drawLine(QPointF(4.8, y), QPointF(x - 2.2, y))
            painter.drawEllipse(QPointF(x, y), 2.2, 2.2)
            painter.drawLine(QPointF(x + 2.2, y), QPointF(19.2, y))
    elif name == "library":
        for x in (3, 8):
            painter.drawRoundedRect(QRectF(x, 4, 3.5, 16), 1, 1)
        painter.translate(13, 5)
        painter.rotate(-13)
        painter.drawRoundedRect(QRectF(0, 0, 4, 15), 1, 1)
    elif name == "game":
        painter.drawRoundedRect(QRectF(2.8, 6.5, 18.4, 11.5), 4.2, 4.2)
        painter.drawLine(QPointF(6, 12), QPointF(10.5, 12))
        painter.drawLine(QPointF(8.25, 9.75), QPointF(8.25, 14.25))
        painter.drawPoint(QPointF(15, 13.5))
        painter.drawPoint(QPointF(17.5, 10.5))
    painter.end()
    return pixmap
