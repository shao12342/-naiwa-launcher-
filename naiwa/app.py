"""总装：把奶蛙、面板、检测引擎、启动器接在一起。"""

from __future__ import annotations

import queue
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRunnable, Qt, QThreadPool, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import autostart
from . import proclaunch
from .config import (
    KIND_DOC,
    KIND_EXE,
    KIND_FOLDER,
    KIND_URL,
    Item,
    Store,
)
from .dialogs import ItemDialog, SettingsDialog, ask_yes_no
from .panel import Panel
from .paths import ASSETS, DATA, LOG_FILE, entry_script
from .pet import PetWindow
from .proclaunch import (
    Launcher,
    default_exe_for_doc,
    fullscreen_rect_in_front,
    guess_kind,
    resolve_target,
)
from .theme import QSS
from .tracker import Tracker

PANEL_HIDE_MS = 0


# ------------------------------------------------------------------ 后台任务
class _Task(QRunnable):
    """把「会卡住」的活扔到后台线程去做。

    2026-12-07 的事故：启动、关闭、把窗口叫到前面这三件事全都跑在 Qt 主线程上，
    而它们底下调的都是会**同步等别人回话**的 Windows API：

      · ShellExecuteW  —— 遇到 Steam / WeGame 这种建 DDE 通道的启动器，会同步
                          等对方回消息，几十秒都有可能；
      · SetForegroundWindow / AttachThreadInput —— 往目标线程发消息，目标一忙就卡住；
      · 关程序的等待循环 —— 程序缩进托盘不退，就得干等满超时。

    主线程一卡，整只蛙就是「未响应」，鼠标点哪都没反应。所以这些都挪到这里来：
    界面线程只负责把结果画出来，后台等多久都不影响界面。

    结果不用 Qt 的信号回传：信号是排队投给「收件人」的，而 QThreadPool 一跑完
    就把 QRunnable 连同上面的信号对象一起销毁，结果会连收件人一起消失（第一版
    就是这么丢的，界面上什么反应都没有）。改成丢进队列，由界面线程的定时器取。
    """

    def __init__(self, fn, on_done, *args) -> None:
        super().__init__()
        self.setAutoDelete(False)        # 生命周期交给 Python 这边管
        self._fn = fn
        self._on_done = on_done
        self._args = args

    def run(self) -> None:
        try:
            result = self._fn(*self._args)
        except Exception as exc:                      # noqa: BLE001
            log_error(exc)
            result = exc
        _results.put((self, self._on_done, result))


_results: "queue.SimpleQueue" = queue.SimpleQueue()
_alive: set = set()          # 握住引用，别让 QRunnable 提前被回收


def run_bg(fn, on_done, *args) -> None:
    """后台跑 fn(*args)，跑完在 UI 线程里调 on_done(结果 或 异常)。"""
    task = _Task(fn, on_done, *args)
    _alive.add(task)
    QThreadPool.globalInstance().start(task)


def drain_results() -> int:
    """在 UI 线程上把后台结果取出来执行。返回这一轮处理了几个。"""
    handled = 0
    while True:
        try:
            task, on_done, result = _results.get_nowait()
        except queue.Empty:
            return handled
        _alive.discard(task)
        handled += 1
        try:
            on_done(result)
        except Exception as exc:                      # noqa: BLE001
            log_error(exc)


class NaiwaApp(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self.app = app
        app.setApplicationName("奶蛙启动助手")
        app.setApplicationDisplayName("奶蛙启动助手")
        app.setStyleSheet(QSS)

        self.store = Store()
        self.launcher = Launcher()
        self.tracker = Tracker(self.store, self.launcher, self)

        self.pet = PetWindow(scale=self.store.settings.pet_scale)
        self.panel = Panel()
        self._panel_open = False
        self._follow_queued = False
        self._busy: set[str] = set()

        self._restore_geometry()
        self._wire()
        self._build_tray()

        self.tracker.changed.connect(self._on_status)
        self.tracker.event.connect(self._on_event)
        self.tracker.refresh()
        self.tracker.start()
        self.pet.show()
        self._sync_panel()

        # 全屏应用在前台时给游戏让路：停动画、停检测，压着奶蛙就把奶蛙收起来
        self._guard = QTimer(self)
        # 300ms 看一眼：fullscreen_rect_in_front 实测 5 微秒，这点开销换的是
        # 「游戏刚切全屏就立刻让开」。以前 1s + 连中两次，最坏要 2 秒奶蛙还
        # 压在游戏画面上，那两秒正好是切独占全屏最容易出问题的时候。
        self._guard.setInterval(300)
        self._guard.timeout.connect(self._guard_tick)
        self._fs_hits = 0
        self._fs_misses = 0
        self._game_paused = False     # 全屏应用在前台：停动画、停检测
        self._game_hidden = False     # 全屏窗口正压着奶蛙：整只收起来
        self._shutting_down = False
        self._guard.start()
        self._guard_tick()

        # 后台任务的结果从这里回到界面线程（启动/关闭/叫窗口都在后台跑）
        self._drain = QTimer(self)
        self._drain.setInterval(60)
        self._drain.timeout.connect(drain_results)
        self._drain.start()

    # ---------------------------------------------------------------- 装配
    def _restore_geometry(self) -> None:
        """站回上次拖到的地方。

        这里崩过一次：`screenAt` 要的是 QPoint，而我传的是一条元组，PySide 把元组摊成
        两个 int 参数直接 TypeError，奶蛙根本站不起来。之所以藏了很久，是因为在那之前
        位置从来就没存下来过，这条恢复分支一次都没走过。
        """
        saved = self.store.pet_pos
        pos = QPoint(int(saved[0]), int(saved[1])) if saved else None
        if pos is not None:
            # 记录的位置可能落在已经不存在的显示器上（外接屏拔了），别把奶蛙丢到人摸不到的地方
            half = QPoint(self.pet.width() // 2, self.pet.height() // 2)
            if not (QApplication.screenAt(pos) or QApplication.screenAt(pos + half)):
                pos = None
        if pos is None:
            avail = QApplication.primaryScreen().availableGeometry()
            pos = QPoint(avail.right() - self.pet.width() - 40,
                         avail.bottom() - self.pet.height() - 24)
        self.pet.move(pos)
        self._clamp_pet()

    def _clamp_pet(self) -> None:
        geo = self.pet.frameGeometry()
        screen = QApplication.screenAt(geo.center()) or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        p = self.pet.pos()
        p.setX(max(avail.left(), min(p.x(), avail.right() - self.pet.width())))
        p.setY(max(avail.top(), min(p.y(), avail.bottom() - self.pet.height())))
        self.pet.move(p)

    def _wire(self) -> None:
        pet, panel = self.pet, self.panel
        pet.panelToggleRequested.connect(self.toggle_panel)
        pet.addRequested.connect(self.add_item)
        pet.settingsRequested.connect(self.open_settings)
        pet.quitRequested.connect(self.quit)
        pet.autostartToggled.connect(self.set_autostart)
        pet.positionSaved.connect(self._remember_pet_pos)
        pet.moved.connect(self._follow_pet)     # 拖着奶蛙走，面板跟着挪

        panel.addRequested.connect(self.add_item)
        panel.settingsRequested.connect(self.open_settings)
        panel.quitRequested.connect(self.quit)
        panel.closeRequested.connect(lambda: self.show_panel(False))
        panel.autostartToggled.connect(self.set_autostart)
        panel.toggled.connect(self.toggle_item)
        panel.checkToggled.connect(self.check_item)
        panel.editRequested.connect(self.edit_item)
        panel.removeRequested.connect(self.remove_item)
        panel.moveRequested.connect(self.move_item)
        panel.revealRequested.connect(self.reveal_item)
        panel.closeAllRequested.connect(self.close_all)
        panel.openAllRequested.connect(self.open_all)
        panel.rescanRequested.connect(self.rescan)

        self.panel.rebuild(self.store.items)
        self._update_chip()
        self._sync_autostart_path()

    def _remember_pet_pos(self) -> None:
        """拖完立刻写盘。

        这里踩过坑：以前直接把 QPoint 传给 setter，QPoint 不能下标取值，槽函数里抛
        TypeError；windowed exe 没有 stderr，Qt 把异常咽了，于是「位置从来没存下来」
        这件事一声不响。所以传元组，并且兜住异常记进 app.log。
        """
        try:
            self.store.pet_pos = (self.pet.x(), self.pet.y())
        except Exception as exc:  # noqa: BLE001
            log_error(exc)

    def _sync_autostart_path(self) -> None:
        """exe 改名、搬家，或者从脚本换成了打包好的 exe：把注册表那条改成现在这个程序。"""
        changed, _message = autostart.sync()
        if not changed:
            return
        self.store.settings.autostart = autostart.is_enabled()
        self.store.save()
        if self.store.settings.bubble:
            self.pet.say("我换了位置，开机自启已经改成现在这个了", 4.5)

    def _build_tray(self) -> None:
        icon_path = ASSETS / "app.ico"
        if not icon_path.exists():
            icon_path = ASSETS / "icon.png"
        self.icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
        self.app.setWindowIcon(self.icon)
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self.icon, self)
        tray.setToolTip("奶蛙启动助手")
        menu = QMenu()
        menu.addAction("显示 / 收起面板", self.toggle_panel)
        menu.addAction("重新扫描进程", self.rescan)
        menu.addSeparator()
        menu.addAction("退出", self.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self.toggle_panel()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        tray.show()
        self.tray = tray

    # ---------------------------------------------------------------- 面板
    def toggle_panel(self) -> None:
        self.show_panel(not self._panel_open)

    def show_panel(self, visible: bool) -> None:
        self._panel_open = visible
        if visible:
            self.panel.rebuild(self.store.items)
            self._place_panel()
            self.panel.show()
            self.panel.pop_in()
            self.tracker.refresh()
            self._sync_panel()
        else:
            self.panel.hide()

    def _place_panel(self) -> None:
        screen = QApplication.screenAt(self.pet.frameGeometry().center()) or QApplication.primaryScreen()
        self.panel.place_near(self.pet.geometry(), screen.availableGeometry())

    def _follow_pet(self) -> None:
        """奶蛙被拖着走，面板得跟着，不能留在原地站着。

        一次拖动会来几十个 moveEvent，而 place_near 里要 adjustSize + 重排网格，
        所以攒到事件循环的空档只做一次。
        """
        if not (self._panel_open and self.panel.isVisible()) or self._follow_queued:
            return
        self._follow_queued = True
        QTimer.singleShot(0, self._do_follow)

    def _do_follow(self) -> None:
        self._follow_queued = False
        if self._panel_open and self.panel.isVisible():
            self._place_panel()

    # ---------------------------------------------------------------- 给游戏让路
    def _foreground_hwnd(self) -> int:
        """前台窗口句柄。单独拆出来是为了测试能注入，不用真去抢焦点。"""
        return proclaunch.foreground_hwnd()

    def _guard_tick(self) -> None:
        """看一眼前台：有全屏应用就让路，压着奶蛙就把奶蛙收起来。

        两件事分开管，因为它们影响的东西不一样：
          · 暂停（停动画 + 停进程检测）—— 只要有全屏应用在前台就做，不管它在
            哪块屏上。进程检测每 1.5 秒扫一遍全表，玩游戏时纯属白烧；
          · 收起（hide）—— 只有全屏窗口真的压在奶蛙身上时才做。玩家常常主屏
            打游戏、副屏放别的，把副屏上那只蛙也一并收掉就是误伤。
        """
        if self._shutting_down:
            return

        if not self.store.settings.game_pause:
            self._fs_hits = self._fs_misses = 0
            if self._game_paused:
                self._set_game_paused(False)
            if self._game_hidden:
                self._game_hidden = False
                self.pet.set_covered(False)
            return

        skip = {int(self.pet.winId())}
        if self.panel.isVisible():
            skip.add(int(self.panel.winId()))
        rect = fullscreen_rect_in_front(skip, self._foreground_hwnd())

        if rect is not None:
            self._fs_hits += 1
            self._fs_misses = 0
        else:
            self._fs_misses += 1
            self._fs_hits = 0

        # 进也两次、出也两次：Alt+Tab 路上那一闪而过的全屏不该把奶蛙冻住，
        # 从游戏切回桌面时也不该让奶蛙闪一下再消失。
        want = self._game_paused
        if not want and self._fs_hits >= 2:
            want = True
        elif want and self._fs_misses >= 2:
            want = False
        if want != self._game_paused:
            self._set_game_paused(want)

        # 收起/放开跟着「暂停」这个已经去抖过的状态走，不跟单帧的 rect 走：
        # 从游戏切出去的那 300ms 里 rect 已经是 None、但不想让奶蛙立刻弹一下。
        covered = self._game_hidden
        if not want:
            covered = False
        elif rect is not None:
            covered = proclaunch.window_overlaps(int(self.pet.winId()), rect)
        if covered != self._game_hidden:
            self._game_hidden = covered
            self.pet.set_covered(covered)
            if covered and self._panel_open:
                # 面板同样挂着 WindowStaysOnTop：开着它就是第二个压游戏上的窗口
                self.show_panel(False)

    def _set_game_paused(self, paused: bool) -> None:
        self._game_paused = paused
        self.pet.set_paused(paused)
        if paused:
            self.tracker.stop()
        else:
            self.tracker.refresh()
            self.tracker.start()

    def _sync_panel(self) -> None:
        self.panel.apply_status(self.tracker.status, *self._counts())
        self.panel.switch_boot.setChecked(autostart.is_enabled())

    def _counts(self) -> tuple[int, int]:
        status = self.tracker.status
        running = 0
        for item in self.store.items:
            st = status.get(item.id)
            if st is not None and st.running:
                running += 1
        return running, len(self.store.items)

    def _update_chip(self) -> None:
        running, total = self._counts()
        self.panel.apply_status(self.tracker.status, running, total)

    # ---------------------------------------------------------------- 状态回调
    def _on_status(self, statuses: dict) -> None:
        self._update_chip()

    def _on_event(self, item_id: str, kind: str, name: str) -> None:
        if not self.store.settings.bubble:
            return
        if kind == "launched":
            text = f"{name} 打开啦"
        elif kind == "opened":
            text = f"{name} 开着呢，给你勾上了"
        elif kind == "closed":
            text = f"{name} 关了"
        elif kind == "died":
            text = f"{name} 刚打开就退出了，可能要点管理员或者已经开着一个了"
        else:
            return
        self.pet.say(text, 4.2 if kind == "died" else 2.8)
        self.pet.wave(1.2 if kind in ("closed", "died") else 1.6)

    # ---------------------------------------------------------------- 开关条目
    def toggle_item(self, item_id: str) -> None:
        """点卡片（方框以外的地方）：没开就开；开着就收进后台 / 从后台调出来。

        **这一条路径永远不关程序。** 关程序只走左边那个方框（`check_item`）。
        以前两者是同一个动作，结果「想把它调出来」和「想关掉它」撞在一起：
        微信缩在托盘里时点一下被当成关闭，永远叫不出来。
        """
        item = self.store.get(item_id)
        if item is None or item_id in self._busy:
            return
        status = self.tracker.status.get(item_id)
        if status and (status.running or status.starting):
            self._cycle_window(item)
        else:
            self.launch_item(item)

    def check_item(self, item_id: str) -> None:
        """点卡片左边的方框：没开就开，开着就关掉（方框上会显示成叉）。"""
        item = self.store.get(item_id)
        if item is None or item_id in self._busy:
            return
        status = self.tracker.status.get(item_id)
        if status and (status.running or status.starting):
            self.close_item(item)
        else:
            self.launch_item(item)

    def _cycle_window(self, item: Item) -> None:
        """收进后台 / 调出来。窗口操作会等别的程序回话，扔后台线程里做。"""
        self._busy.add(item.id)
        pids = self.tracker.pids_for(item)

        def done(result: object) -> None:
            self._busy.discard(item.id)
            if isinstance(result, BaseException):
                self.pet.say(f"{item.name} 没动成：{result}", 3.4)
                return
            if result == "backgrounded":
                self.pet.say(f"{item.name} 收到后台了", 2.6)
            elif result == "restored":
                self.pet.say(f"{item.name} 调出来了", 2.6)
            else:
                self.pet.say(f"{item.name} 没有窗口可以收，要关就点左边的方框", 3.6)
                return
            QTimer.singleShot(300, self._refresh_now)

        run_bg(proclaunch.cycle_window, done, pids)

    def launch_item(self, item: Item) -> None:
        self._busy.add(item.id)
        self.tracker.mark_starting(item.id)
        self._update_chip()

        def done(result: object) -> None:
            self._busy.discard(item.id)
            ok = bool(getattr(result, "ok", False)) and not isinstance(result, BaseException)
            if not ok:
                self.tracker.clear_pending(item.id)
                message = getattr(result, "message", "") or str(result) or "未知错误"
                self.pet.say(f"{item.name} 打不开：{message}", 3.6)
                QTimer.singleShot(0, self._refresh_now)
                return
            if item.collapse:
                self.show_panel(False)
            # 起进程要一点时间，稍后主动扫一遍
            for delay in (350, 1200, 2600):
                QTimer.singleShot(delay, self._refresh_now)

        run_bg(self.launcher.launch, done, item)

    def close_item(self, item: Item, quiet: bool = False) -> None:
        if self.store.settings.close_confirm and not quiet:
            parent = self.panel if self._panel_open else None
            if not ask_yes_no(parent, "要关掉吗", f"关掉「{item.name}」？没保存的东西可能会丢。"):
                return
        if item.id in self._busy:
            return
        self._busy.add(item.id)
        # 快照 + 我们自己起的句柄 pid 都算上：只认快照的话，匹配不到的条目
        # 点「关掉」会说"没检测到进程"，实际进程还活着。
        pids = self.tracker.pids_for(item)
        graceful = self.store.settings.graceful_close

        def done(result: object) -> None:
            self._busy.discard(item.id)
            if isinstance(result, BaseException):
                message = f"关闭出错：{result}"
            else:
                message = str(result)
            if not quiet:
                self.pet.say(f"{item.name}：{message}", 3.0)
            QTimer.singleShot(250, self._refresh_now)
            QTimer.singleShot(1500, self._refresh_now)

        run_bg(self.launcher.close, done, item, pids, graceful)

    def close_all(self) -> None:
        running = [i for i in self.store.items
                   if self.tracker.status.get(i.id) and self.tracker.status[i.id].running]
        if not running:
            self.pet.say("现在没有开着的程序呀")
            return
        for item in running:
            self.close_item(item, quiet=True)
        self.pet.say(f"把 {len(running)} 个都关了")

    def open_all(self) -> None:
        todo = [i for i in self.store.items
                if not (self.tracker.status.get(i.id) and self.tracker.status[i.id].running)]
        if not todo:
            self.pet.say("都已经开着了")
            return
        for item in todo:
            self.launch_item(item)
        self.pet.say(f"一起打开 {len(todo)} 个")

    def rescan(self) -> None:
        self.tracker.refresh()
        running, total = self._counts()
        self.pet.say(f"扫完了：{running} / {total} 开着")

    def _refresh_now(self) -> None:
        self.tracker.refresh()
        for item_id in list(self._busy):
            st = self.tracker.status.get(item_id)
            if st is None or not st.starting:
                # 要么真的开起来了，要么黄了，都不该再锁着这一行
                self._busy.discard(item_id)

    # ---------------------------------------------------------------- 条目增删改
    def add_item(self) -> None:
        dlg = ItemDialog(None, self.panel if self._panel_open else None)
        if dlg.exec() and dlg.result_item is not None:
            item = dlg.result_item
            self.store.add(item)
            self.panel.rebuild(self.store.items)
            self.tracker.refresh()
            self.pet.say(f"加好了：{item.name}")

    def edit_item(self, item_id: str) -> None:
        item = self.store.get(item_id)
        if item is None:
            return
        dlg = ItemDialog(item, self.panel)
        if dlg.exec() and dlg.result_item is not None:
            updated = dlg.result_item
            idx = next((n for n, i in enumerate(self.store.items) if i.id == item_id), None)
            if idx is not None:
                self.store.items[idx] = updated
                self.store.save()
                self.panel.rebuild(self.store.items)
                self.tracker.refresh()

    def remove_item(self, item_id: str) -> None:
        item = self.store.get(item_id)
        if item is None:
            return
        parent = self.panel if self._panel_open else None
        if not ask_yes_no(parent, "从面板上删掉？", f"只删掉「{item.name}」这一条，程序本身不会被删。"):
            return
        self.launcher.forget(item_id)
        self.store.remove(item_id)
        self.panel.rebuild(self.store.items)
        self.pet.say(f"删掉了 {item.name}")

    def move_item(self, item_id: str, delta: int) -> None:
        self.store.move(item_id, delta)
        self.panel.rebuild(self.store.items)

    def reveal_item(self, item_id: str) -> None:
        item = self.store.get(item_id)
        if item is None:
            return
        target = Path(item.target.strip().strip('"'))
        if target.is_dir():
            _open_path(str(target))
            return
        if target.exists():
            _select_in_explorer(str(target))
            return
        self.pet.say("这个路径现在不在了")

    # ---------------------------------------------------------------- 设置
    def open_settings(self) -> None:
        dlg = SettingsDialog(self.store.settings, self.panel if self._panel_open else None)
        dlg.scaleChanged.connect(self.pet.set_scale)      # 拖滑块当场看效果
        accepted = bool(dlg.exec())
        if accepted:
            dlg.apply_to(self.store.settings)
            self.store.save()
            self.tracker.set_interval(self.store.settings.poll_ms)
            self.pet.set_scale(self.store.settings.pet_scale)
            self._fs_hits = self._fs_misses = 0   # 开关可能刚被改，让守卫从头判一次
            self._set_game_paused(False)
            if self._game_hidden:
                self._game_hidden = False
                self.pet.set_covered(False)
        else:
            # 按取消：滑块试看的大小要退回去，自启也别动。
            # 以前不管点确定还是取消，只要拨过自启开关就真的改了注册表。
            self.pet.set_scale(self.store.settings.pet_scale)
        if accepted and dlg.boot_changed:
            self.set_autostart(dlg.boot_wanted)
        elif not accepted:
            self.panel.switch_boot.setChecked(autostart.is_enabled())

    def set_autostart(self, enable: bool) -> None:
        ok, message = autostart.set_enabled(enable)
        self.store.settings.autostart = autostart.is_enabled()
        self.store.save()
        self.panel.switch_boot.setChecked(self.store.settings.autostart)
        if ok:
            self.pet.say(message)
        else:
            self.pet.say(message, 4.0)

    # ---------------------------------------------------------------- 退出
    def quit(self) -> None:
        # 先掐掉所有定时器再拆窗口：这两个定时器（60ms 取后台结果、300ms 判全屏）
        # 会在 panel/pet 已经开始销毁之后还往里伸手 —— app.log 里那两条
        # "Internal C++ object (ItemCard) already deleted" 就是这么来的。
        self._shutting_down = True
        self._drain.stop()
        self._guard.stop()
        self.tracker.stop()
        self.pet.set_paused(True)
        self.store.pet_pos = (self.pet.x(), self.pet.y())   # 元组，别传 QPoint，理由见 _remember_pet_pos
        self.store.save()
        if self.tray:
            self.tray.hide()
        self.panel.close()
        self.pet.close()
        self.app.quit()


def _open_path(path: str) -> None:
    subprocess.Popen(["explorer.exe", path], close_fds=True)


def _select_in_explorer(path: str) -> None:
    subprocess.Popen(f'explorer /select,"{path}"', shell=True, close_fds=True)


# ------------------------------------------------------------------ 单实例
_lock = None


def acquire_single_instance(app: QApplication) -> bool:
    """已经有一个奶蛙在跑就返回 False，避免开机自启 + 手动双击开出一堆。"""
    global _lock
    from PySide6.QtCore import QSharedMemory

    shm = QSharedMemory("naiwa-launcher-single-instance")
    if shm.attach():
        shm.detach()
        return False
    if not shm.create(1):
        return True  # 建不了也拦不住，继续跑
    _lock = shm
    return True


def log_error(exc: BaseException) -> None:
    """任何没兜住的错都记到 data\\app.log。

    打包成 windowed exe 之后没有控制台，异常默认只往 stderr 打一遍就消失，
    用户和开发者都看不见 —— 所以必须落到文件里。
    """
    try:
        import time
        import traceback

        DATA.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] "
                     f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}\n")
    except OSError:
        pass


def install_error_log() -> None:
    """让 Qt 槽函数里冒出来的异常也进 app.log，别再静默消失。"""
    def hook(kind, value, tb):
        try:
            exc = value if isinstance(value, BaseException) else kind(str(value))
            log_error(exc)
        except Exception:  # noqa: BLE001
            pass
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = hook
