"""用 QPainter 现画的线性小图标，避免依赖字体里的符号。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

BOX = 24.0


def _pen(color: str, width: float) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_close(p: QPainter) -> None:
    p.drawLine(QPointF(7.5, 7.5), QPointF(16.5, 16.5))
    p.drawLine(QPointF(16.5, 7.5), QPointF(7.5, 16.5))


def _draw_plus(p: QPainter) -> None:
    p.drawLine(QPointF(12, 6.5), QPointF(12, 17.5))
    p.drawLine(QPointF(6.5, 12), QPointF(17.5, 12))


def _draw_check(p: QPainter) -> None:
    p.drawPolyline([QPointF(6.4, 12.6), QPointF(10.4, 16.4), QPointF(17.6, 7.6)])


def _draw_gear(p: QPainter) -> None:
    import math

    p.drawEllipse(QRectF(9.1, 9.1, 5.8, 5.8))
    for i in range(8):
        a = math.radians(i * 45)
        c, s = math.cos(a), math.sin(a)
        p.drawLine(QPointF(12 + c * 6.9, 12 + s * 6.9), QPointF(12 + c * 9.6, 12 + s * 9.6))


def _draw_pencil(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(5.0, 19.0)
    path.lineTo(6.2, 14.6)
    path.lineTo(15.2, 5.6)
    path.lineTo(18.4, 8.8)
    path.lineTo(9.4, 17.8)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(13.4, 7.4), QPointF(16.6, 10.6))


def _draw_trash(p: QPainter) -> None:
    p.drawLine(QPointF(5.5, 7.2), QPointF(18.5, 7.2))
    p.drawLine(QPointF(9.6, 7.2), QPointF(9.6, 5.0))
    p.drawLine(QPointF(14.4, 7.2), QPointF(14.4, 5.0))
    p.drawLine(QPointF(9.6, 5.0), QPointF(14.4, 5.0))
    path = QPainterPath()
    path.moveTo(7.2, 7.6)
    path.lineTo(8.2, 18.4)
    path.quadTo(8.3, 19.4, 9.3, 19.4)
    path.lineTo(14.7, 19.4)
    path.quadTo(15.7, 19.4, 15.8, 18.4)
    path.lineTo(16.8, 7.6)
    p.drawPath(path)
    p.drawLine(QPointF(10.6, 10.4), QPointF(10.9, 16.4))
    p.drawLine(QPointF(13.4, 10.4), QPointF(13.1, 16.4))


def _draw_folder(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(4.2, 8.0)
    path.lineTo(4.2, 17.4)
    path.quadTo(4.2, 19.0, 5.8, 19.0)
    path.lineTo(18.2, 19.0)
    path.quadTo(19.8, 19.0, 19.8, 17.4)
    path.lineTo(19.8, 9.6)
    path.quadTo(19.8, 8.0, 18.2, 8.0)
    path.lineTo(11.8, 8.0)
    path.lineTo(9.8, 5.4)
    path.quadTo(9.4, 5.0, 8.8, 5.0)
    path.lineTo(5.8, 5.0)
    path.quadTo(4.2, 5.0, 4.2, 6.6)
    path.closeSubpath()
    p.drawPath(path)


def _draw_power(p: QPainter) -> None:
    path = QPainterPath()
    path.arcMoveTo(QRectF(6.0, 6.6, 12.0, 12.0), 68)
    path.arcTo(QRectF(6.0, 6.6, 12.0, 12.0), 68, -316)
    p.drawPath(path)
    p.drawLine(QPointF(12, 4.2), QPointF(12, 10.4))


def _draw_milk(p: QPainter) -> None:
    p.drawLine(QPointF(9.4, 4.4), QPointF(14.6, 4.4))
    path = QPainterPath()
    path.moveTo(9.4, 4.4)
    path.lineTo(10.2, 8.2)
    path.lineTo(10.2, 19.0)
    path.quadTo(10.2, 20.2, 11.4, 20.2)
    path.lineTo(12.6, 20.2)
    path.quadTo(13.8, 20.2, 13.8, 19.0)
    path.lineTo(13.8, 8.2)
    path.lineTo(14.6, 4.4)
    p.drawPath(path)
    p.drawLine(QPointF(10.2, 12.4), QPointF(13.8, 12.4))


def _draw_dots(p: QPainter) -> None:
    for x in (7.0, 12.0, 17.0):
        p.drawPoint(QPointF(x, 12.0))


def _draw_refresh(p: QPainter) -> None:
    path = QPainterPath()
    path.arcMoveTo(QRectF(5.4, 5.4, 13.2, 13.2), 60)
    path.arcTo(QRectF(5.4, 5.4, 13.2, 13.2), 60, 280)
    p.drawPath(path)
    p.drawPolyline([QPointF(14.4, 3.8), QPointF(17.2, 7.0), QPointF(13.4, 8.6)])


def _draw_rocket(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(12.0, 3.8)
    path.quadTo(17.6, 8.0, 15.4, 15.0)
    path.lineTo(8.6, 15.0)
    path.quadTo(6.4, 8.0, 12.0, 3.8)
    p.drawPath(path)
    p.drawEllipse(QRectF(10.6, 8.0, 2.8, 2.8))
    p.drawPolyline([QPointF(8.6, 15.0), QPointF(7.2, 19.4), QPointF(10.2, 17.2)])
    p.drawPolyline([QPointF(15.4, 15.0), QPointF(16.8, 19.4), QPointF(13.8, 17.2)])


DRAWERS = {
    "close": _draw_close,
    "plus": _draw_plus,
    "check": _draw_check,
    "gear": _draw_gear,
    "pencil": _draw_pencil,
    "trash": _draw_trash,
    "folder": _draw_folder,
    "power": _draw_power,
    "milk": _draw_milk,
    "dots": _draw_dots,
    "refresh": _draw_refresh,
    "rocket": _draw_rocket,
}


def pixmap(name: str, color: str, size: int = 18, width: float = 1.9) -> QPixmap:
    ratio = 2
    pm = QPixmap(size * ratio, size * ratio)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(ratio)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(_pen(color, width))
    painter.scale(size / BOX, size / BOX)
    drawer = DRAWERS.get(name)
    if drawer:
        drawer(painter)
    painter.end()
    return pm


def icon(name: str, color: str, size: int = 18, width: float = 1.9) -> QIcon:
    return QIcon(pixmap(name, color, size, width))
