"""自动检测：定时扫描进程，把每个条目的运行状态算出来。

用户手动双击 exe 打开程序时，这里也会发现并把勾打上。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from .config import Item, Store, MATCH_PATH
from .proclaunch import Launcher, Proc, ProcessIndex

SHORT_LIFE = 15.0   # 自己起的进程活不过这么久就算"秒退"


@dataclass
class Status:
    """一个条目此刻的运行状态。"""

    running: bool = False
    pids: list[int] = field(default_factory=list)
    ours: bool = False        # 是我们自己启动的
    starting: bool = False    # 点了但还没检测到，给个"启动中"的观感
    message: str = ""

    @property
    def label(self) -> str:
        if self.starting:
            return "启动中…"
        if self.running:
            if self.ours:
                return "运行中 · 我帮你开的"
            return "运行中 · 检测到进程" + (f" ({len(self.pids)})" if len(self.pids) > 1 else "")
        if self.message == "died":
            return "刚才打开又自己退出了"
        return "没在运行"


class Tracker(QObject):
    """定时刷新状态；状态有变化才发信号，省得界面瞎闪。"""

    changed = Signal(dict)              # item_id -> Status
    event = Signal(str, str, str)       # item_id, 事件名(opened/closed/launched/failed), 文本

    def __init__(self, store: Store, launcher: Launcher, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.launcher = launcher
        self.index = ProcessIndex()
        self.status: dict[str, Status] = {}
        self._pending: dict[str, float] = {}   # item_id -> 点击启动的时间戳（秒）
        self._died_until: dict[str, float] = {}  # item_id -> "自己退出了"还提示到什么时候
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._timer.timeout.connect(self.refresh)
        self._ms = 1500
        self.set_interval(self.store.settings.poll_ms)

    # ---- 生命周期 ----
    def set_interval(self, ms: int) -> None:
        self._ms = max(400, int(ms))
        self._timer.start(self._ms)

    def start(self) -> None:
        # 之前这里只 refresh 不 start：stop() 之后再 start() 定时器根本回不来，
        # 全屏暂停解除之后检测就死了。
        self._timer.start(self._ms)
        self.refresh()

    def stop(self) -> None:
        self._timer.stop()

    # ---- 核心 ----
    def refresh(self) -> None:
        # 只有“按完整路径”检测需要读取进程的 image path。以前每轮都会读取
        # 系统中所有进程的路径；这些 Win32 调用发生在 Qt 主线程，进程多时会拖慢界面。
        path_names = {
            item.exe_name
            for item in self.store.items
            if not item.ephemeral and item.match_by == MATCH_PATH and item.exe_name
        }
        self.index.refresh(path_names)
        now = time.monotonic()
        out: dict[str, Status] = {}
        events: list[tuple[str, str, str]] = []

        for item in self.store.items:
            old = self.status.get(item.id, Status())
            new = self._status_of(item, now)
            out[item.id] = new
            if new.running:
                self._pending.pop(item.id, None)

            if new.running and not old.running:
                kind = "launched" if new.ours else "opened"
                events.append((item.id, kind, item.name))
            elif new.message == "died" and old.message != "died":
                events.append((item.id, "died", item.name))
            elif old.running and not new.running and not old.starting:
                events.append((item.id, "closed", item.name))

        self.status = out
        self.changed.emit(out)
        for ev in events:
            self.event.emit(*ev)

    def _status_of(self, item: Item, now: float) -> Status:
        if item.ephemeral:
            return Status()

        ours = self.launcher.is_ours_alive(item.id)
        procs = self.index.matching(item)
        pids = [p.pid for p in procs]

        if ours and procs:
            pids = list(dict.fromkeys([*[p.pid for p in procs]]))
            return Status(running=True, pids=pids, ours=True)
        if ours:
            # 句柄还在，但快照里没匹配到（提权进程、或者路径匹配太严）
            return Status(running=True, pids=[], ours=True)
        if procs:
            return Status(running=True, pids=pids, ours=False)

        # 我们自己起的进程没多久就自己没了 -> 说清楚，别默默变回没在运行
        died_until = self._died_until.get(item.id)
        if died_until is not None:
            if now < died_until:
                return Status(message="died")
            self._died_until.pop(item.id, None)

        exit_info = self.launcher.consume_exit(item.id)
        if exit_info is not None:
            self._pending.pop(item.id, None)
            started = self.launcher.started_at(item.id)
            lifetime = exit_info[1] - started if started else 999.0
            if lifetime < SHORT_LIFE:
                self._died_until[item.id] = now + 8.0
                return Status(message="died")
            return Status()

        stamp = self._pending.get(item.id)
        if stamp is None:
            return Status()
        # 拿得到句柄的可以多等一会儿（大游戏冷启动慢）；提权启动的没有句柄，只等 8 秒
        limit = 20.0 if self.launcher.has_handle(item.id) else 8.0
        if now - stamp < limit:
            return Status(starting=True, message="启动中")
        self._pending.pop(item.id, None)
        return Status()

    # ---- 外部事件 ----
    def mark_starting(self, item_id: str) -> None:
        self._pending[item_id] = time.monotonic()
        self._died_until.pop(item_id, None)   # 又点了一次，旧的"自己退出了"提示作废

    def clear_pending(self, item_id: str) -> None:
        self._pending.pop(item_id, None)

    def pids_for(self, item: Item) -> list[int]:
        """点"关掉"时要处理的进程：快照匹配到的，加上我们自己起的那个。

        快照只认进程名/路径对得上的；我们自己 Popen 起、或 adopt 接手的进程
        万一匹配不到（比如启动器套娃、检测被关掉），句柄里的 pid 是唯一线索。
        """
        status = self.status.get(item.id)
        pids = list(status.pids) if status else []
        ours = self.launcher.our_pid(item.id)
        if ours and ours not in pids:
            pids.append(ours)
        return pids

    def external_pids(self, item: Item) -> list[int]:
        return [p.pid for p in self.index.matching(item)]
