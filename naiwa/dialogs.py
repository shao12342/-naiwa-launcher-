"""添加 / 编辑条目、设置窗口。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSlider,
    QFormLayout,
    QVBoxLayout,
    QWidget,
)

from . import autostart
from .config import (
    KIND_DOC,
    KIND_EXE,
    KIND_FOLDER,
    KIND_URL,
    MATCH_NAME,
    MATCH_NONE,
    MATCH_PATH,
    Item,
    Settings,
)
from .paths import DATA
from .proclaunch import default_exe_for_doc, guess_kind, resolve_target
from .theme import T, QSS, ui_font
from .widgets import Switch

MATCH_CHOICES = [
    (MATCH_PATH, "按程序自动检测（推荐）"),
    (MATCH_NAME, "只按进程名检测（同名就算）"),
    (MATCH_NONE, "不检测（只在我们自己启动时打勾）"),
]


def ask_yes_no(parent: QWidget | None, title: str, text: str) -> bool:
    """要不要做这件事。

    不用 QMessageBox.question 那个静态快捷方式：它来不及在弹出前加 StaysOnTop，
    而面板和奶蛙是常驻置顶窗口，确认框会弹在面板底下看不见。
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    box.setWindowFlags(box.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
    return box.exec() == QMessageBox.StandardButton.Yes


class BaseDialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(QSS)
        self.setFont(ui_font(9.2))
        self.setModal(True)
        self.setMinimumWidth(520)
        # 面板和奶蛙都是 StaysOnTop 的窗口，对话框不加同一条就会被面板压在底下
        # —— 从面板上点「＋」时对话框其实弹了，只是看不见。
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

    def _hint(self, text: str) -> QLabel:
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setFont(ui_font(8.3))
        lab.setStyleSheet(f"color:{T.ink2};background:{T.pink_soft};border-radius:10px;padding:8px 10px;")
        return lab


class ItemDialog(BaseDialog):
    """加一个要启动的东西。支持直接把文件拖进来。"""

    def __init__(self, item: Item | None = None, parent: QWidget | None = None) -> None:
        super().__init__("编辑启动项" if item else "添加启动项", parent)
        self.setAcceptDrops(True)
        self._editing = item
        self.result_item: Item | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        root.addLayout(form)

        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("显示在面板上的名字，比如「星露谷」")
        form.addRow("名字", self.ed_name)

        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.ed_target = QLineEdit()
        self.ed_target.setPlaceholderText("程序 / 文件 / 文件夹 / 网址，可以直接拖进来")
        self.btn_browse = _btn("浏览…")
        path_row.addWidget(self.ed_target, 1)
        path_row.addWidget(self.btn_browse)
        form.addRow("路径", path_row)

        self.ed_args = QLineEdit()
        self.ed_args.setPlaceholderText("可选，比如 -windowed 或存档路径")
        form.addRow("参数", self.ed_args)

        self.ed_workdir = QLineEdit()
        self.ed_workdir.setPlaceholderText("留空 = 用程序自己所在的文件夹")
        form.addRow("起始位置", self.ed_workdir)

        self.cb_match = QComboBox()
        for _val, text in MATCH_CHOICES:
            self.cb_match.addItem(text)
        form.addRow("运行状态", self.cb_match)

        opts = QHBoxLayout()
        opts.setSpacing(14)
        self.ck_admin = QCheckBox("以管理员身份运行")
        self.ck_max = QCheckBox("启动后最大化")
        self.ck_min = QCheckBox("启动后最小化")
        self.ck_collapse = QCheckBox("打开后收起面板")
        for ck in (self.ck_admin, self.ck_max, self.ck_min, self.ck_collapse):
            opts.addWidget(ck)
        opts.addStretch(1)
        root.addLayout(opts)

        self.lbl_detect = self._hint("拖进来或选完路径后，这里会说明怎么判断它开没开。")
        root.addWidget(self.lbl_detect)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        box.accepted.connect(self._on_accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

        self.btn_browse.clicked.connect(self._browse)
        # 路径框的检测要防抖：每敲一个字符都去解析 .lnk（老实现是拉一个
        # powershell 进程），打字就卡成幻灯片了。停手 250ms 再算。
        self._probe = QTimer(self)
        self._probe.setSingleShot(True)
        self._probe.setInterval(250)
        self._probe.timeout.connect(self._refresh_detect)
        self.ed_target.textChanged.connect(lambda _t: self._probe.start())

        if item:
            self._load_item(item)
        else:
            self.ed_target.setFocus()

    # ---- 填充 ----
    def _load_item(self, item: Item) -> None:
        self.ed_name.setText(item.name)
        self.ed_target.setText(item.target)
        self.ed_args.setText(item.args)
        self.ed_workdir.setText(item.workdir)
        self.cb_match.setCurrentIndex(max(0, [m for m, _ in MATCH_CHOICES].index(item.match_by))
                                      if item.match_by in [m for m, _ in MATCH_CHOICES] else 0)
        self.ck_admin.setChecked(item.admin)
        self.ck_max.setChecked(item.maximize)
        self.ck_min.setChecked(item.minimize)
        self.ck_collapse.setChecked(item.collapse)
        self._refresh_detect()

    # ---- 拖放 ----
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if path:
                self.ed_target.setText(path)
                if not self.ed_name.text().strip():
                    self.ed_name.setText(Path(path).stem)
                event.acceptProposedAction()

    # ---- 行为 ----
    def _browse(self) -> None:
        start = self.ed_target.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要启动的程序或文件", start,
            "可执行文件 / 快捷方式 (*.exe *.lnk *.bat *.cmd *.msi *.com);;"
            "所有文件 (*)",
        )
        if not path:
            path = QFileDialog.getExistingDirectory(self, "或者选一个文件夹", start)
        if path:
            self.ed_target.setText(path)
            if not self.ed_name.text().strip():
                self.ed_name.setText(Path(path).stem or "新条目")

    def _refresh_detect(self) -> None:
        target = self.ed_target.text().strip().strip('"')
        if not target:
            self.lbl_detect.setText("拖进来或选完路径后，这里会说明怎么判断它开没开。")
            return
        kind = guess_kind(target)
        if kind == KIND_FOLDER:
            self.lbl_detect.setText("这是一个文件夹：点一下就打开，不参与打勾。")
            return
        if kind == KIND_URL:
            self.lbl_detect.setText("这是一个网址：交给浏览器打开，不参与打勾。")
            return
        if kind == KIND_DOC:
            exe = default_exe_for_doc(target)
            if exe:
                self.lbl_detect.setText(
                    f"这是文档，会用默认程序打开。运行状态按 <b>{Path(exe).name}</b> 检测："
                    "它开着就打勾（注意同类型的其它文件也会让它打勾）。"
                )
            else:
                self.lbl_detect.setText("这是文档：点一下打开；因为看不出是谁在打开它，打勾只记录我们自己启动的状态。")
            return
        exe, args, workdir = resolve_target(target)
        if exe:
            self.lbl_detect.setText(
                f"检测到真实程序：<b>{Path(exe).name}</b>"
                "（快捷方式已经帮你解析好了，关的时候也关这个）"
            )
        else:
            self.lbl_detect.setText(
                f"运行状态按 <b>{Path(target).name}</b> 检测："
                "你自己双击这个 exe，奶蛙也会自动打勾。"
            )

    def _on_accept(self) -> None:
        target = self.ed_target.text().strip().strip('"')
        if not target:
            self.ed_target.setFocus()
            self.lbl_detect.setText("总得告诉我启动什么呀，路径是空的。")
            return
        kind = guess_kind(target)
        if kind in (KIND_EXE, KIND_DOC, KIND_FOLDER) and not Path(target).exists():
            self.lbl_detect.setText(f"这个路径不存在：{target}")
            return
        self.result_item = self.build_item(target, kind)
        self.accept()

    def build_item(self, target: str, kind: str) -> Item:
        name = self.ed_name.text().strip() or Path(target.rstrip('"')).stem or "新条目"
        idx = max(0, min(len(MATCH_CHOICES) - 1, self.cb_match.currentIndex()))
        match_by = MATCH_CHOICES[idx][0]
        exe = ""
        args = self.ed_args.text().strip()
        workdir = self.ed_workdir.text().strip()
        if kind == KIND_EXE:
            resolved, extra, wd = resolve_target(target)
            exe = resolved or ""
            if resolved and not args and extra:
                args = extra
            if resolved and not workdir:
                workdir = wd
        elif kind == KIND_DOC:
            exe = default_exe_for_doc(target)
            if not exe:
                match_by = MATCH_NONE
        if kind in (KIND_FOLDER, KIND_URL):
            match_by = MATCH_NONE

        base = self._editing
        item = Item(
            id=base.id if base else Item.new_id(),
            name=name,
            target=target,
            kind=kind,
            args=args,
            workdir=workdir,
            exe_path=exe,
            match_by=match_by,
            admin=self.ck_admin.isChecked(),
            maximize=self.ck_max.isChecked(),
            minimize=self.ck_min.isChecked(),
            collapse=self.ck_collapse.isChecked(),
            enabled=True if base is None else base.enabled,
            note=base.note if base else "",
        )
        return item


class SettingsDialog(BaseDialog):
    """检测节奏、关闭方式、奶蛙大小。"""

    scaleChanged = Signal(float)

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__("奶蛙的设置", parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(12)
        root.addLayout(form)

        self.cb_poll = QComboBox()
        for ms, text in [(500, "0.5 秒（最灵敏）"), (1000, "1 秒"), (1500, "1.5 秒（推荐）"),
                         (3000, "3 秒"), (5000, "5 秒（最省资源）")]:
            self.cb_poll.addItem(text, ms)
        idx = self.cb_poll.findData(settings.poll_ms)
        self.cb_poll.setCurrentIndex(idx if idx >= 0 else 2)
        form.addRow("自动检测间隔", self.cb_poll)

        self.cb_close = QComboBox()
        self.cb_close.addItem("先请程序自己退出，不行再结束（推荐）", True)
        self.cb_close.addItem("直接结束进程", False)
        idx = self.cb_close.findData(settings.graceful_close)
        self.cb_close.setCurrentIndex(max(0, idx))
        form.addRow("关闭方式", self.cb_close)

        self.ck_confirm = QCheckBox("关程序之前先问我一下")
        self.ck_confirm.setChecked(settings.close_confirm)
        form.addRow("", self.ck_confirm)

        self.ck_bubble = QCheckBox("让奶蛙说话（开开关关的时候冒气泡）")
        self.ck_bubble.setChecked(settings.bubble)
        form.addRow("", self.ck_bubble)

        self.ck_game = QCheckBox("有全屏应用在前台时，奶蛙自动藏起来并暂停检测（玩游戏用）")
        self.ck_game.setChecked(settings.game_pause)
        form.addRow("", self.ck_game)

        scale_row = QHBoxLayout()
        self.sl_scale = QSlider(Qt.Orientation.Horizontal)
        self.sl_scale.setRange(70, 160)
        self.sl_scale.setValue(int(settings.pet_scale * 100))
        self.sl_scale.setFixedWidth(180)
        self.lbl_scale = QLabel(f"{settings.pet_scale:.0%}")
        scale_row.addWidget(self.sl_scale)
        scale_row.addWidget(self.lbl_scale)
        scale_row.addStretch(1)
        form.addRow("奶蛙大小", scale_row)

        boot_row = QHBoxLayout()
        self.sw_boot = Switch(autostart.is_enabled())
        boot_row.addWidget(self.sw_boot)
        self.lbl_boot = QLabel("开机后奶蛙自动站在桌面上")
        boot_row.addWidget(self.lbl_boot)
        boot_row.addStretch(1)
        form.addRow("开机自启", boot_row)

        path_row = QHBoxLayout()
        self.lbl_path = QLabel(str(DATA))
        self.lbl_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_path.setFont(ui_font(8.3))
        self.lbl_path.setStyleSheet(f"color:{T.ink2};")
        btn_open = _btn("打开配置文件夹")
        path_row.addWidget(self.lbl_path, 1)
        path_row.addWidget(btn_open)
        form.addRow("配置存放", path_row)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

        self.sl_scale.valueChanged.connect(
            lambda v: (self.lbl_scale.setText(f"{v / 100:.0%}"), self.scaleChanged.emit(v / 100))
        )
        btn_open.clicked.connect(self._open_data)
        self._boot_before = autostart.is_enabled()

    def _open_data(self) -> None:
        from .proclaunch import _shell_open

        DATA.mkdir(parents=True, exist_ok=True)
        _shell_open(str(DATA))

    # ---- 结果 ----
    def apply_to(self, settings: Settings) -> Settings:
        settings.poll_ms = int(self.cb_poll.currentData())
        settings.graceful_close = bool(self.cb_close.currentData())
        settings.close_confirm = self.ck_confirm.isChecked()
        settings.bubble = self.ck_bubble.isChecked()
        settings.game_pause = self.ck_game.isChecked()
        settings.pet_scale = self.sl_scale.value() / 100.0
        return settings

    @property
    def boot_changed(self) -> bool:
        return self.sw_boot.isChecked() != self._boot_before

    @property
    def boot_wanted(self) -> bool:
        return self.sw_boot.isChecked()


def _btn(text: str):
    from PySide6.QtWidgets import QPushButton

    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b
