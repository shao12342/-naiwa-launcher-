"""几个自绘小控件：开关、圆角卡片、勾选框画法。"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from .theme import T, color, ui_font


class Switch(QAbstractButton):
    """小开关，用文字旁边那种 iOS 样式。"""

    toggled_by_user = Signal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._knob = 1.0 if checked else 0.0
        self.setFixedSize(40, 22)
        self.clicked.connect(self._on_click)

    def _on_click(self) -> None:
        self._knob_target = 1.0 if self.isChecked() else 0.0
        anim = QPropertyAnimation(self, b"knob", self)
        anim.setDuration(140)
        anim.setStartValue(self._knob)
        anim.setEndValue(self._knob_target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._anim = anim  # noqa: 保持引用
        self.toggled_by_user.emit(self.isChecked())

    def getKnob(self) -> float:
        return self._knob

    def setKnob(self, value: float) -> None:
        self._knob = value
        self.update()

    knob = property(getKnob, setKnob)

    def setChecked(self, checked: bool) -> None:  # noqa: D102
        super().setChecked(checked)
        self._knob = 1.0 if checked else 0.0
        self.update()

    def sizeHint(self):
        from PySide6.QtCore import QSize

        return QSize(40, 22)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        r = h / 2 - 1
        track = QColor(T.pink_deep) if self.isChecked() else QColor(T.line2)
        if not self.isEnabled():
            track.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), r, r)

        d = h - 8
        x = 4 + (w - 8 - d) * self._knob
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, 4, d, d))
        p.end()


def paint_check(p: QPainter, rect: QRectF, checked: bool, enabled: bool = True,
                hovering: bool = False, closing_hint: bool = False) -> None:
    """方框 / 打勾 / 打叉。

    checked 时粉底白勾；closing_hint 时同一个位置画白叉 —— 意思很直白：
    点在勾上会变成关掉它。这样「关闭」永远只发生在这一个方框上。
    """
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    r = min(rect.width(), rect.height())
    box = QRectF(rect.x(), rect.y(), r, r)
    radius = r * 0.32
    if checked:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.pink_deep) if enabled else color(T.ink3))
        p.drawRoundedRect(box, radius, radius)
        pen = QPen(QColor("#FFFFFF"))
        pen.setWidthF(max(1.6, r * 0.13))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if closing_hint:
            m = r * 0.28
            p.drawLine(box.topLeft() + _pt(box, m / r, m / r),
                       box.topLeft() + _pt(box, 1 - m / r, 1 - m / r))
            p.drawLine(box.topLeft() + _pt(box, 1 - m / r, m / r),
                       box.topLeft() + _pt(box, m / r, 1 - m / r))
            return
        p.drawPolyline([
            box.topLeft() + _pt(box, 0.24, 0.54),
            box.topLeft() + _pt(box, 0.43, 0.72),
            box.topLeft() + _pt(box, 0.77, 0.29),
        ])
        return
    p.setBrush(QColor("#FFFFFF") if enabled else color(T.milk))
    pen = QPen(QColor(T.pink_dim) if hovering else QColor(T.line2))
    pen.setWidthF(max(1.3, r * 0.09))
    p.setPen(pen)
    p.drawRoundedRect(box.adjusted(pen.widthF() / 2, pen.widthF() / 2,
                                   -pen.widthF() / 2, -pen.widthF() / 2),
                      radius, radius)


def _pt(rect: QRectF, fx: float, fy: float):
    from PySide6.QtCore import QPointF

    return QPointF(rect.width() * fx, rect.height() * fy)


def fit_text(text: str, max_px: float, base_size: float = 10.0,
             weight=None) -> str:
    """给 HTML 片段用的字号微调（简单估算，避免文字溢出）。"""
    if max_px <= 0:
        return text
    est = sum(1.05 if ord(ch) > 0x2E80 else 0.55 for ch in text) * base_size
    if est <= max_px:
        return text
    scale = max(0.72, max_px / est)
    size = round(base_size * scale, 1)
    bold = " font-weight:600;" if weight else ""
    return (f'<span style="font-size:{size}pt;{bold}">{text}</span>')
