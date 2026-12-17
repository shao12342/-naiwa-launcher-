"""面板：奶蛙旁边展开的那块卡片，条目都在这里开关。"""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons
from .config import Item
from .theme import T, color, ui_font
from .tracker import Status
from .widgets import Switch, paint_check

CARD_H = 56                     # 网格里的卡片比原来矮一点点
CHECK = 20
TOOL = 20                       # 悬浮小按钮的边长
COLS = 3                        # 一行三个，一屏大概 3×2
GAP = 10
PANEL_W = 672                   # 336 的两倍，摊成三列正好
PAD_L, PAD_R = 12, 10           # 卡片内边距


def _alive(widget: QWidget | None) -> bool:
    """C++ 那一半还在不在。

    面板一重建，旧卡片就进了 deleteLater；而检测引擎的定时器还在跑，下一轮
    apply_status 再碰它就是 libshiboken 的 "Internal C++ object already deleted"，
    这条错已经往 app.log 里记过两次了。
    """
    if widget is None:
        return False
    try:
        from shiboken6 import isValid
    except ImportError:          # 没装 shiboken6 就只能当它还活着
        return True
    return isValid(widget)


class ItemCard(QFrame):
    """一块卡片：左边方框（勾/叉=开机关机）+ 名字 + 状态；鼠标上去才长出小按钮。

    两种点击，分得很清：
      · 点左边那个方框 —— 开 / 关程序。开着的时候鼠标移上去，勾会变成叉。
      · 点卡片其它地方 —— 收进后台（最小化）/ 从后台调出来，永远不关程序。
    """

    toggled = Signal(str)          # 点卡片空白处：收进后台 / 调出来
    checkClicked = Signal(str)     # 点左边方框：开 / 关
    editRequested = Signal(str)
    removeRequested = Signal(str)
    moveRequested = Signal(str, int)
    revealRequested = Signal(str)

    def __init__(self, item: Item, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.status = Status()
        self._hover = False
        self._pressed = False
        self._over_box = False
        self._pressed_on_box = False
        self._name_full = item.name
        self._state_full = ""
        self.setFixedHeight(CARD_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)        # 鼠标经过方框时要把勾变成叉
        self.setToolTip("点左边的方框：打开 / 关掉\n点卡片其它地方：收到后台 / 调出来")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(PAD_L + CHECK + 8, 0, PAD_R, 0)
        lay.setSpacing(2)

        col = QVBoxLayout()
        col.setSpacing(1)
        self.name = QLabel()
        f = ui_font(9.4)
        f.setBold(True)
        self.name.setFont(f)
        self.name.setStyleSheet(f"color:{T.ink}; background:transparent; border:none;")
        self.name.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

        self.state = QLabel()
        self.state.setFont(ui_font(7.9))
        self.state.setStyleSheet("background:transparent;border:none;")
        col.addWidget(self.name)
        col.addWidget(self.state)
        lay.addLayout(col, 1)

        self.btn_edit = self._tool("pencil", "编辑")
        self.btn_reveal = self._tool("folder", "打开所在位置")
        self.btn_del = self._tool("trash", "删除")
        # 不进布局：悬浮时浮在右上角，平时看不见，也不占文字的位置
        self._tools = (self.btn_edit, self.btn_reveal, self.btn_del)
        self.btn_edit.clicked.connect(lambda: self.editRequested.emit(self.item.id))
        self.btn_reveal.clicked.connect(lambda: self.revealRequested.emit(self.item.id))
        self.btn_del.clicked.connect(lambda: self.removeRequested.emit(self.item.id))

        self._apply_status()
        self._set_tools_visible(False)

    def _tool(self, icon_name: str, tip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setIcon(icons.icon(icon_name, T.ink2, 13, 1.7))
        btn.setIconSize(QSize(13, 13))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tip)
        btn.setAutoRaise(True)
        btn.setFixedSize(TOOL, TOOL)
        btn.setStyleSheet(
            f"QToolButton{{border:none;background:transparent;border-radius:7px;}}"
            f"QToolButton:hover{{background:{T.pink_soft};}}"
        )
        return btn

    # ---- 状态 ----
    def set_status(self, status: Status) -> None:
        if (status.running, status.starting, status.ours, status.pids, status.message) == (
            self.status.running, self.status.starting, self.status.ours,
            self.status.pids, self.status.message
        ):
            return
        self.status = status
        self._apply_status()
        self.update()

    def _apply_status(self) -> None:
        s = self.status
        if s.starting:
            text, tint = "启动中…", T.amber
        elif s.running:
            # 卡片只有 194 宽，"· N 个进程" 量出来 149px 会顶破，去掉一个「个」字刚好放下
            extra = "" if len(s.pids) <= 1 else f" · {len(s.pids)} 进程"
            text = ("运行中 · 我开的" + extra) if s.ours else ("运行中 · 检测到进程" + extra)
            tint = T.green
        elif s.message == "died":
            text, tint = "刚才打开又自己退出了", T.amber
        elif self.item.ephemeral:
            text, tint = self.item.detect_label, T.ink3
        else:
            text, tint = "没在运行", T.ink3
        if not self.item.enabled:
            text, tint = "已停用", T.ink3
        self._state_full = text
        self.state.setStyleSheet(f"color:{tint};background:transparent;border:none;")
        self._elide()

    # ---- 尺寸 ----
    def resizeEvent(self, event) -> None:  # noqa: N802
        y = (self.height() - TOOL) // 2
        x = self.width() - PAD_R - TOOL
        for btn in reversed(self._tools):        # 从右往左：删除、位置、编辑
            btn.move(x, y)
            x -= TOOL + 2
        self._elide()
        super().resizeEvent(event)

    def _elide(self) -> None:
        """卡片只有 ~190 宽，名字和状态长了就省略号，不能把卡片撑破。"""
        avail = max(24, self.width() - (PAD_L + CHECK + 8) - PAD_R)
        for lbl, full in ((self.name, self._name_full), (self.state, self._state_full)):
            lbl.setText(QFontMetrics(lbl.font()).elidedText(
                full, Qt.TextElideMode.ElideRight, avail))

    # ---- 交互 ----
    def _box_rect(self) -> QRectF:
        """左边那个方框的位置（点它才是开/关）。"""
        return QRectF(PAD_L, (self.height() - CHECK) / 2, CHECK, CHECK)

    def _hits_box(self, pos) -> bool:
        # 方框本身只有 20 像素，判定区往外放宽一点，免得贴着边点不中
        return self._box_rect().adjusted(-6, -6, 6, 6).contains(QPointF(pos))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._pressed_on_box = self._hits_box(event.position())
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            on_box = self._pressed_on_box
            self._pressed = False
            self._pressed_on_box = False
            if self.rect().contains(event.position().toPoint()):
                # 点在方框上 = 开/关；点别处 = 收到后台/调出来
                if on_box:
                    self.checkClicked.emit(self.item.id)
                else:
                    self.toggled.emit(self.item.id)
            self.update()
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        over = self._hits_box(event.position())
        if over != self._over_box:
            self._over_box = over
            self.update()
        super().mouseMoveEvent(event)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self._set_tools_visible(True)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self._over_box = False
        self._set_tools_visible(False)
        self.update()

    def _set_tools_visible(self, visible: bool) -> None:
        for b in self._tools:
            b.setVisible(visible)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu()
        running = self.status.running or self.status.starting
        act = menu.addAction("关掉程序" if running else "打开")
        act.triggered.connect(lambda: self.checkClicked.emit(self.item.id))
        if running:
            menu.addAction("收到后台 / 调出来",
                           lambda: self.toggled.emit(self.item.id))
        menu.addSeparator()
        menu.addAction("上移", lambda: self.moveRequested.emit(self.item.id, -1))
        menu.addAction("下移", lambda: self.moveRequested.emit(self.item.id, +1))
        menu.addAction("编辑…", lambda: self.editRequested.emit(self.item.id))
        menu.addAction("打开所在位置", lambda: self.revealRequested.emit(self.item.id))
        menu.addSeparator()
        del_act = menu.addAction("删除")
        del_act.triggered.connect(lambda: self.removeRequested.emit(self.item.id))
        menu.exec(event.globalPos())

    # ---- 画 ----
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        running = self.status.running
        if running:
            bg = QColor(T.pink_soft)
            border = QColor(T.pink_dim)
        elif self._hover:
            bg = QColor(T.card_hover)
            border = QColor(T.line2)
        else:
            bg = QColor(T.card)
            border = QColor(T.line)
        p.setBrush(bg)
        pen = QPen(border)
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.drawRoundedRect(r, 14, 14)

        box = QRectF(PAD_L, (self.height() - CHECK) / 2, CHECK, CHECK)
        if self.item.ephemeral:
            # 文件夹 / 网址永远勾不上，画个"打开"箭头而不是方框，免得看着像坏了
            pen = QPen(QColor(T.ink3))
            pen.setWidthF(1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 7, 7)
            m = CHECK * 0.30
            p.drawLine(QPointF(box.left() + m, box.bottom() - m),
                       QPointF(box.right() - m, box.top() + m))
            p.drawLine(QPointF(box.right() - m, box.top() + m),
                       QPointF(box.right() - m, box.top() + m + m * 0.85))
            p.drawLine(QPointF(box.right() - m, box.top() + m),
                       QPointF(box.right() - m - m * 0.85, box.top() + m))
        else:
            live = running or self.status.starting
            # 鼠标停在方框上时，勾变成叉：这一下是「关掉」，不是「打开」
            paint_check(p, box, live,
                        enabled=self.item.enabled, hovering=self._hover,
                        closing_hint=bool(live and (self._over_box or self._pressed_on_box)))
        p.end()


class Panel(QWidget):
    """浮在桌面上的启动台面板。"""

    addRequested = Signal()
    settingsRequested = Signal()
    quitRequested = Signal()
    autostartToggled = Signal(bool)
    toggled = Signal(str)
    checkToggled = Signal(str)
    closeAllRequested = Signal()
    openAllRequested = Signal()
    rescanRequested = Signal()
    editRequested = Signal(str)
    removeRequested = Signal(str)
    moveRequested = Signal(str, int)
    revealRequested = Signal(str)
    closeRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setFixedWidth(PANEL_W)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame(self)
        card.setObjectName("panelCard")
        card.setStyleSheet(
            f"#panelCard{{background:{T.milk};border:1px solid {T.line2};border-radius:22px;}}"
            f"QLabel{{background:transparent;border:none;}}"
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(34)
        shadow.setColor(color("#8A6B72", 70))
        shadow.setOffset(0, 8)
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        root = QVBoxLayout(card)
        root.setContentsMargins(16, 14, 14, 12)
        root.setSpacing(10)

        # --- 标题行 ---
        head = QHBoxLayout()
        head.setSpacing(8)
        brand = QLabel("奶蛙启动台")
        f = ui_font(11.5)
        f.setBold(True)
        brand.setFont(f)
        brand.setStyleSheet(f"color:{T.ink};")
        self.chip = QLabel("0 / 0 在跑")
        self.chip.setFont(ui_font(8.3))
        self.chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.chip.setStyleSheet(
            f"color:{T.pink_deep};background:{T.pink_soft};border-radius:9px;padding:2px 8px;"
        )
        head.addWidget(brand)
        head.addWidget(self.chip)
        head.addStretch(1)
        self.btn_add = self._head_button("plus", "添加程序", T.pink_deep)
        self.btn_menu = self._head_button("dots", "更多", T.ink2)
        self.btn_close = self._head_button("close", "收起面板", T.ink2)
        for b in (self.btn_add, self.btn_menu, self.btn_close):
            head.addWidget(b)
        root.addLayout(head)
        self.btn_add.clicked.connect(self.addRequested)
        self.btn_close.clicked.connect(self.closeRequested)
        self.btn_menu.clicked.connect(self._show_menu)

        # --- 搜索 ---
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选一下…")
        self.search.setClearButtonEnabled(True)
        self.search.setFont(ui_font(9.2))
        self.search.textChanged.connect(self._refilter)
        root.addWidget(self.search)

        # --- 列表 ---
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            f"QScrollBar:vertical{{background:transparent;width:8px;margin:2px 2px 2px 0;}}"
            f"QScrollBar::handle:vertical{{background:{T.line2};border-radius:4px;min-height:28px;}}"
            f"QScrollBar::handle:vertical:hover{{background:{T.pink_dim};}}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
        )
        self.list_host = QWidget()
        self.list_host.setStyleSheet("background:transparent;")
        self.list_lay = QGridLayout(self.list_host)
        self.list_lay.setContentsMargins(0, 2, 0, 2)
        self.list_lay.setHorizontalSpacing(GAP)
        self.list_lay.setVerticalSpacing(GAP)
        self.list_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._spacer: QSpacerItem | None = None
        self.scroll.setWidget(self.list_host)
        # 钉死两行：一屏就是 3×2，第 7 个开始往下滚，面板不许越长越高
        self.scroll.setMinimumHeight(2 * CARD_H + GAP + 4)
        self.scroll.setMaximumHeight(2 * CARD_H + GAP + 4)
        root.addWidget(self.scroll, 1)

        self.empty = QLabel("还没有要启动的东西\n点右上角的 + 加一个")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setFont(ui_font(9.2))
        self.empty.setStyleSheet(f"color:{T.ink3};")
        self.empty.setVisible(False)
        root.addWidget(self.empty)

        # --- 底部 ---
        foot = QHBoxLayout()
        foot.setSpacing(8)
        tip = QLabel("点一下卡片：开 / 关")
        tip.setFont(ui_font(8.3))
        tip.setStyleSheet(f"color:{T.ink3};")
        foot.addWidget(tip)
        foot.addStretch(1)
        self.btn_close_all = QPushButton("全部关掉")
        self.btn_close_all.setFont(ui_font(8.7))
        self.btn_close_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_all.setStyleSheet(
            f"QPushButton{{border:1px solid {T.line2};border-radius:9px;padding:4px 10px;"
            f"background:#FFFFFF;color:{T.ink2};}}"
            f"QPushButton:hover{{border-color:{T.pink_dim};color:{T.pink_deep};}}"
        )
        self.btn_close_all.clicked.connect(self.closeAllRequested)
        foot.addWidget(self.btn_close_all)
        root.addLayout(foot)

        # --- 开机自启行 ---
        boot = QHBoxLayout()
        boot.setSpacing(8)
        boot_label = QLabel("开机自启")
        boot_label.setFont(ui_font(8.7))
        boot_label.setStyleSheet(f"color:{T.ink2};")
        self.switch_boot = Switch(False)
        boot.addWidget(boot_label)
        boot.addWidget(self.switch_boot)
        boot.addStretch(1)
        self.btn_settings = QPushButton("设置")
        self.btn_settings.setFont(ui_font(8.7))
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.clicked.connect(self.settingsRequested)
        boot.addWidget(self.btn_settings)
        root.addLayout(boot)
        self.switch_boot.toggled_by_user.connect(self.autostartToggled)

        self.cards: dict[str, ItemCard] = {}
        self._order: list[str] = []       # 卡片的原始顺序（网格按它排，筛掉就跳过）

    def _head_button(self, icon_name: str, tip: str, tint: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setIcon(icons.icon(icon_name, tint, 17, 1.9))
        btn.setToolTip(tip)
        btn.setAutoRaise(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedSize(28, 28)
        btn.setStyleSheet(
            "QToolButton{border:none;background:transparent;border-radius:9px;}"
            f"QToolButton:hover{{background:{T.pink_soft};}}"
        )
        return btn

    def _show_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("添加程序…", lambda: self.addRequested.emit())
        menu.addSeparator()
        menu.addAction("全部打开", lambda: self.openAllRequested.emit())
        menu.addAction("全部关掉", lambda: self.closeAllRequested.emit())
        menu.addSeparator()
        menu.addAction("重新扫描进程", lambda: self.rescanRequested.emit())
        menu.addAction("设置…", lambda: self.settingsRequested.emit())
        menu.addSeparator()
        menu.addAction("退出奶蛙", lambda: self.quitRequested.emit())
        menu.exec(self.btn_menu.mapToGlobal(self.btn_menu.rect().bottomLeft()))

    # ---- 列表维护 ----
    def rebuild(self, items: list[Item]) -> None:
        for card in self.cards.values():
            card.deleteLater()
        self.cards.clear()
        self._order = [it.id for it in items]
        for item in items:
            card = ItemCard(item, self.list_host)
            card.toggled.connect(self.toggled)
            card.checkClicked.connect(self.checkToggled)
            card.editRequested.connect(self.editRequested)
            card.removeRequested.connect(self.removeRequested)
            card.moveRequested.connect(self.moveRequested)
            card.revealRequested.connect(self.revealRequested)
            self.cards[item.id] = card
        self.empty.setVisible(not items)
        self.search.setVisible(bool(items) and len(items) > COLS)
        self._refilter(self.search.text())

    def _relayout(self, shown: list[str]) -> None:
        """按当前可见顺序重排网格：筛掉的那几块直接抽走，中间不留空洞。"""
        for cid in self._order:
            card = self.cards.get(cid)
            if _alive(card):
                self.list_lay.removeWidget(card)
        live = [cid for cid in shown if _alive(self.cards.get(cid))]
        for i, cid in enumerate(live):
            self.list_lay.addWidget(self.cards[cid], i // COLS, i % COLS)
        if self._spacer is not None:
            self.list_lay.removeItem(self._spacer)
        rows = max(1, -(-len(live) // COLS))
        self._spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self.list_lay.addItem(self._spacer, rows, 0, 1, COLS)
        self.list_host.updateGeometry()

    def apply_status(self, statuses: dict[str, Status], running: int, total: int) -> None:
        for item_id, card in self.cards.items():
            if not _alive(card):
                continue
            st = statuses.get(item_id)
            if st:
                card.set_status(st)
        self.chip.setText(f"{running} / {total} 在跑")
        self.chip.setVisible(total > 0)

    def _refilter(self, text: str) -> None:
        needle = (text or "").strip().lower()
        shown: list[str] = []
        for cid in self._order:
            card = self.cards.get(cid)
            if not _alive(card):
                continue
            hit = (not needle
                   or needle in card.item.name.lower()
                   or needle in card.item.target.lower())
            card.setVisible(hit)
            if hit:
                shown.append(cid)
        self._relayout(shown)

    # ---- 位置与动画 ----
    def place_near(self, pet_rect: QRect, screen: QRect) -> None:
        self.adjustSize()
        size = self.sizeHint().expandedTo(self.minimumSizeHint())
        w, h = max(self.width(), size.width()), min(size.height(), screen.height() - 24)
        self.setFixedHeight(max(220, h))
        gap = 10
        # 先挑「真放得下」的那一边：面板拉宽到 672 之后，奶蛙靠右时右边往往放不下，
        # 以前硬夹在屏幕内就会压到奶蛙身上。两边都放不下才退回去夹。
        fits_right = pet_rect.right() + gap + w <= screen.right() - 8
        fits_left = pet_rect.left() - gap - w >= screen.left() + 8
        if fits_right:
            x = pet_rect.right() + gap
        elif fits_left:
            x = pet_rect.left() - w - gap
        else:
            x = max(screen.left() + 8, min(pet_rect.right() + gap, screen.right() - w - 8))
        y = pet_rect.bottom() - h
        y = max(screen.top() + 8, min(y, screen.bottom() - h - 8))
        self.move(x, y)

    def pop_in(self) -> None:
        self.setWindowOpacity(0.0)
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(150)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._pop = anim  # noqa

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.closeRequested.emit()
            return
        super().keyPressEvent(event)
