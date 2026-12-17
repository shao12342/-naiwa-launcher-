"""桌宠本体：一个透明的、可以拖来拖去的小奶蛙。

单击 = 展开/收起面板
拖动 = 换位置
右键 = 菜单
程序开/关 = 换挥手表情感个气泡
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from .paths import ASSETS
from .theme import T, color, ui_font

BASE_W, BASE_H = 240, 272          # 画布（含气泡区）
SPRITE_H = 192                     # 奶蛙身高
BOTTOM_GAP = 10
DRAG_THRESHOLD = 5


class PetWindow(QWidget):
    panelToggleRequested = Signal()
    addRequested = Signal()
    settingsRequested = Signal()
    quitRequested = Signal()
    autostartToggled = Signal(bool)
    showPanelRequested = Signal(bool)
    positionSaved = Signal()
    moved = Signal()                     # 每次挪动窗口都发一次，面板靠它跟着走

    def __init__(self, scale: float = 1.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("点一下展开面板，拖一拖换位置，右键有更多")

        self._idle = self._load("pet_idle.png")
        self._wave = self._load("pet_wave.png")
        self._scale = max(0.6, min(1.8, scale))
        self._phase = 0.0
        self._waving_until = 0.0
        self._bubble = ""
        self._bubble_until = 0.0
        self._drag_pos: QPoint | None = None
        self._pressed_at: QPoint | None = None
        self._dragging = False
        self._hover = False

        self._tick = QTimer(self)
        self._tick.setInterval(40)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()

        self._bubble_timer = QTimer(self)
        self._bubble_timer.setSingleShot(True)
        self._bubble_timer.timeout.connect(self._hide_bubble)

        self._sync_size()

    # ---- 资源 ----
    def _load(self, name: str) -> QImage:
        img = QImage(str(ASSETS / name))
        if img.isNull():  # 素材丢了也不崩，画个圆脸顶着
            img = QImage(256, 256, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
        return img.convertToFormat(QImage.Format.Format_ARGB32)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.6, min(1.8, scale))
        self._sync_size()
        self.update()

    def _sync_size(self) -> None:
        self.setFixedSize(round(BASE_W * self._scale), round(BASE_H * self._scale))

    # ---- 动画 ----
    def _now(self) -> float:
        import time

        return time.monotonic()

    IDLE_MS = 110          # 待机呼吸 10fps 就够；以前 40ms 满帧跑，实测占掉待机 CPU 的七成
    LIVE_MS = 35           # 只有挥手 / 气泡 / 拖拽 / 悬停时才满帧

    def _on_tick(self) -> None:
        prev_ms = self._tick.interval()
        # 悬停不算「live」：它只是个静态高亮，进出时 enterEvent/leaveEvent 已经
        # update 过一次了。以前把它算进满帧条件，鼠标一停在蛙身上就白烧 28fps
        # 去重画一个根本没变化的窗口。
        live = bool(self._bubble) or self._waving_until > self._now() or self._dragging
        self._tick.setInterval(self.LIVE_MS if live else self.IDLE_MS)
        # 用**上一帧**的间隔算相位：interval() 刚刚被改成新值，拿它算会让帧率
        # 切换的那一帧多跳一下，呼吸看着就是一顿。
        self._phase += 0.055 * prev_ms / 40.0
        now = self._now()
        if self._bubble and now >= self._bubble_until:
            self._bubble = ""
        if self._waving_until and now >= self._waving_until:
            self._waving_until = 0.0
        self.update()

    def set_paused(self, paused: bool) -> None:
        """停掉动画：不重绘、不烧 CPU。藏不藏由 set_covered 单独决定。"""
        if paused:
            self._tick.stop()
            self._bubble_timer.stop()
            self._bubble = ""
            self._pressed_at = None
            self._drag_pos = None
            self._dragging = False
            self._hover = False
            return
        if not self._tick.isActive():
            self._tick.start()
        self.update()

    def set_covered(self, covered: bool) -> None:
        """全屏窗口正压着奶蛙时整只退场，别跟游戏抢 z 序。

        以前全屏时只「暂停」不「收起」：窗口还挂在 WindowStaysOnTop 上，于是玩
        CS:GO 的时候一只不动的奶蛙就卡在游戏画面正上方，比会动的更碍事。更糟的是
        这块 240×272 的窗口只要 visible 就照样吃鼠标（透明背景不影响命中测试），
        游戏里那一小块区域直接点不下去。所以这里干脆 hide。
        """
        if covered:
            if self.isVisible():
                self.hide()
            return
        if not self.isVisible():
            self.show()          # WA_ShowWithoutActivating，不会把焦点从游戏抢回来
        self.update()

    def wave(self, seconds: float = 1.6) -> None:
        self._waving_until = self._now() + seconds
        self.update()

    def say(self, text: str, seconds: float = 2.8) -> None:
        if not text:
            return
        self._bubble = text
        self._bubble_until = self._now() + seconds
        self._bubble_timer.start(int(seconds * 1000) + 60)
        self.update()

    def _hide_bubble(self) -> None:
        self._bubble = ""
        self.update()

    # ---- 几何 ----
    def _sprite_rect(self) -> QRectF:
        img = self._current()
        h = SPRITE_H * self._scale
        w = h * (img.width() / max(1, img.height()))
        bob = math.sin(self._phase) * 2.4 * self._scale
        breathe = 1.0 + math.sin(self._phase * 0.8) * 0.012
        w *= breathe
        h *= 2 - breathe
        x = (self.width() - w) / 2
        y = self.height() - BOTTOM_GAP * self._scale - h + bob
        return QRectF(x, y, w, h)

    def _current(self) -> QImage:
        if self._waving_until and not self._wave.isNull():
            return self._wave
        return self._idle

    def _bubble_font(self):
        return ui_font(9.8 * max(1.0, self._scale))

    def _bubble_rect(self) -> QRectF | None:
        if not self._bubble:
            return None
        font = self._bubble_font()
        fm = QFontMetricsF(font)
        pad_x, pad_y = 13, 9
        max_w = 216 * self._scale
        words = self._bubble
        # 简单折行：中文按宽度切
        lines: list[str] = []
        cur = ""
        for ch in words:
            if fm.horizontalAdvance(cur + ch) > max_w - 2 * pad_x:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        text_w = max(fm.horizontalAdvance(line) for line in lines)
        line_h = fm.height()
        w = min(max_w, text_w + 2 * pad_x)
        h = line_h * len(lines) + 2 * pad_y
        sprite = self._sprite_rect()
        x = max(2.0, min(self.width() - w - 2, sprite.center().x() - w / 2))
        y = max(2.0, sprite.top() - h - 10 * self._scale)
        return QRectF(x, y, w, h)

    # ---- 命中测试：透明的地方不挡点击 ----
    def _hit(self, pos: QPoint) -> bool:
        rect = self._sprite_rect()
        if not rect.contains(QPointF(pos)):
            return False
        img = self._current()
        local = QPointF(pos) - rect.topLeft()
        ix = int(local.x() * img.width() / max(1.0, rect.width()))
        iy = int(local.y() * img.height() / max(1.0, rect.height()))
        if not (0 <= ix < img.width() and 0 <= iy < img.height()):
            return False
        return ((img.pixel(ix, iy) >> 24) & 0xFF) > 16

    # ---- 事件 ----
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if self._hit(event.position().toPoint()):
                self._pressed_at = event.globalPosition().toPoint()
                self._drag_pos = self.frameGeometry().topLeft() - self._pressed_at
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._pressed_at is not None and self._drag_pos is not None:
            gp = event.globalPosition().toPoint()
            if not self._dragging and (gp - self._pressed_at).manhattanLength() > DRAG_THRESHOLD:
                self._dragging = True
            if self._dragging:
                self.move(gp + self._drag_pos)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        was_drag = self._dragging
        pressed = self._pressed_at
        self._pressed_at = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._hit(event.position().toPoint())
                       else Qt.CursorShape.OpenHandCursor)
        if was_drag:
            self._clamp_to_screen()
            self.positionSaved.emit()
            event.accept()
            return
        if pressed is not None and self._hit(event.position().toPoint()):
            self.panelToggleRequested.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self.moved.emit()      # 拖着走的时候面板要跟着，靠的就是这一下

    def _clamp_to_screen(self) -> None:
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        p = self.pos()
        p.setX(max(avail.left(), min(p.x(), avail.right() - self.width())))
        p.setY(max(avail.top(), min(p.y(), avail.bottom() - self.height())))
        self.move(p)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update()          # 悬停高亮现在就画，不用等下一个 tick

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu()
        menu.addAction("显示 / 收起面板", lambda: self.panelToggleRequested.emit())
        menu.addAction("添加程序…", lambda: self.addRequested.emit())
        menu.addSeparator()
        act = menu.addAction("开机自启")
        act.setCheckable(True)
        from . import autostart

        act.setChecked(autostart.is_enabled())
        act.toggled.connect(lambda on: self.autostartToggled.emit(bool(on)))
        menu.addAction("设置…", lambda: self.settingsRequested.emit())
        menu.addSeparator()
        menu.addAction("退出奶蛙", lambda: self.quitRequested.emit())
        menu.exec(event.globalPos())

    # ---- 画 ----
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = self._sprite_rect()
        img = self._current()

        # 脚下的小影子，让它"站"在桌面上
        sh_w = rect.width() * 0.52
        sh_h = sh_w * 0.16
        shadow = QRectF(rect.center().x() - sh_w / 2,
                        self.height() - BOTTOM_GAP * self._scale - sh_h * 0.6,
                        sh_w, sh_h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("#B99AA4", 70 if not self._hover else 95))
        p.drawEllipse(shadow)

        if self._hover:
            p.setPen(QPen(color(T.pink, 90), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-6, -6, 6, 6), 22, 26)

        p.drawImage(rect.toAlignedRect(), img)

        bub = self._bubble_rect()
        if bub is not None:
            self._paint_bubble(p, bub)
        p.end()

    def _paint_bubble(self, p: QPainter, rect: QRectF) -> None:
        tail = 8 * self._scale
        path = QPainterPath()
        r = 12 * self._scale
        path.addRoundedRect(rect, r, r)
        cx = rect.center().x()
        path.moveTo(cx - tail, rect.bottom() - 1)
        path.lineTo(cx, rect.bottom() + tail)
        path.lineTo(cx + tail, rect.bottom() - 1)
        p.setPen(QPen(color(T.line2), 1))
        p.setBrush(QColor("#FFFFFF"))
        p.drawPath(path.simplified())

        font = self._bubble_font()
        p.setFont(font)
        p.setPen(QColor(T.ink))
        fm = QFontMetricsF(font)
        y = rect.top() + fm.ascent() + 9
        cur = ""
        for ch in self._bubble:
            if fm.horizontalAdvance(cur + ch) > rect.width() - 26:
                p.drawText(QPointF(rect.left() + 13, y), cur)
                y += fm.height()
                cur = ch
            else:
                cur += ch
        if cur:
            p.drawText(QPointF(rect.left() + 11, y), cur)

    # ---- 对外 ----
    def center_point(self) -> QPoint:
        rect = self._sprite_rect().toAlignedRect()
        return self.mapToGlobal(rect.center())

    def sprite_global_rect(self) -> QRect:
        return QRect(self.mapToGlobal(self._sprite_rect().topLeft().toPoint()),
                     self._sprite_rect().size().toSize())

    def size_hint_qsize(self) -> QSize:
        return self.size()
