"""启动 / 关闭 / 检测外部程序（只用标准库 + ctypes，不额外装依赖）。

两种状态来源：
1. 我们自己 Start 的进程（握着进程句柄，最准）；
2. 进程快照按路径/进程名匹配（覆盖"用户自己双击 exe"的情况）。
"""

from __future__ import annotations

import ctypes
import os
import re
import struct
import subprocess
import sys
import time
import ctypes.wintypes as wt
from dataclasses import dataclass, field
from pathlib import Path

from .config import Item, KIND_DOC, KIND_EXE, KIND_FOLDER, KIND_URL, MATCH_NAME, MATCH_NONE, MATCH_PATH
from .paths import canonical_key

IS_WINDOWS = sys.platform == "win32"

TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
SYNCHRONIZE = 0x0010
STILL_ACTIVE = 259
WAIT_TIMEOUT = 0x00000102
WM_CLOSE = 0x0010

SW_HIDE = 0
SW_SHOWMINNOACTIVE = 7
SW_SHOWNORMAL = 1
SW_SHOWMAXIMIZED = 3
SW_MINIMIZE = 6

kernel32 = ctypes.windll.kernel32 if IS_WINDOWS else None
user32 = ctypes.windll.user32 if IS_WINDOWS else None
shell32 = ctypes.windll.shell32 if IS_WINDOWS else None

if IS_WINDOWS:
    # 显式声明签名，64 位下句柄才不会被截断成 32 位
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wt.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
    kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, wt.UINT]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        ctypes.c_void_p, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)
    ]
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.IsWindowVisible.argtypes = [wt.HWND]
    # 找窗口 / 把缩进托盘的程序叫出来时要用的几个
    user32.GetForegroundWindow.restype = wt.HWND
    user32.GetWindowTextLengthW.argtypes = [wt.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
    user32.GetWindow.restype = wt.HWND
    user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wt.BOOL
    user32.IsIconic.argtypes = [wt.HWND]
    user32.IsIconic.restype = wt.BOOL
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.SetForegroundWindow.restype = wt.BOOL
    user32.BringWindowToTop.argtypes = [wt.HWND]
    user32.BringWindowToTop.restype = wt.BOOL
    # 抢前台不用 AttachThreadInput：它会把本线程的输入队列挂到目标线程上，
    # 目标一旦忙（微信这种），我们自己的窗口就跟着一起「未响应」。
    # SwitchToThisWindow 是 Alt+Tab 走的那条路，不受前台权限限制，也不往
    # 目标线程同步发消息；FlashWindowEx 只是让任务栏按钮闪，更不会阻塞。
    user32.SwitchToThisWindow.argtypes = [wt.HWND, wt.BOOL]
    user32.SwitchToThisWindow.restype = None
    user32.FlashWindowEx.argtypes = [ctypes.c_void_p]
    user32.FlashWindowEx.restype = wt.BOOL
    # 抬 z 序：不发消息、不夺焦点，绝不会把调用方拖住
    user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.SetWindowPos.restype = wt.BOOL
    # 合成一次 Alt 按下：这是解开「后台程序不许抢前台」那条限制的老办法，
    # 投递完立刻返回，不像 AttachThreadInput 那样要等对方线程
    user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
    user32.keybd_event.restype = None
    # 挂接前的体检：对方线程在不在正常处理消息。卡住的窗口绝不能挂上去，
    # 那是 2026-12-07 那次「未响应」的正因。
    user32.IsHungAppWindow.argtypes = [wt.HWND]
    user32.IsHungAppWindow.restype = wt.BOOL
    user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
    user32.AttachThreadInput.restype = wt.BOOL
    kernel32.GetCurrentThreadId.restype = wt.DWORD
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    shell32.ShellExecuteW.argtypes = [
        wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int
    ]
    # 参数按 Windows 自己的规矩切（下面 _split_args 用）。原来的 shlex(posix=False)
    # 会把引号留在 token 里，带空格的参数就全坏了。
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wt.LPWSTR)
    shell32.CommandLineToArgvW.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    # 进程枚举：CreateToolhelp32Snapshot 的返回是句柄，不声明 argtypes 的话
    # 这个 int 会被当 C int 传下去，64 位上句柄被截成 32 位。
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.Process32FirstW.restype = wt.BOOL
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.Process32NextW.restype = wt.BOOL
    # 监视器句柄同理，漏声明会让「判断用户在玩游戏」静默失效
    user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetMonitorInfoW.restype = wt.BOOL
    user32.EnumWindows.argtypes = [ctypes.c_void_p, wt.LPARAM]
    user32.EnumWindows.restype = wt.BOOL


class _ProcessEntry32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * MAX_PATH),
    ]


@dataclass
class Proc:
    pid: int
    name: str            # 小写进程名，如 game.exe
    path: str = ""       # 小写完整路径，可能因为权限读不到而为空
    ppid: int = 0        # 父进程。有些程序是「壳起壳、壳再起界面」，找窗口要顺着往下走


@dataclass
class LaunchResult:
    ok: bool
    message: str = ""
    pid: int | None = None
    tracked: bool = False   # 是否握有进程句柄可持续跟踪


class Launcher:
    """负责起进程、留句柄。"""

    def __init__(self) -> None:
        # item_id -> (Popen | 句柄, 启动时间)
        self.handles: dict[str, object] = {}
        # item_id -> 我们自己起的（或接手的）那个进程的 pid。
        # 句柄只用来判活；要杀进程得拿 pid，快照匹配不到时靠它兜底。
        self.ours_pid: dict[str, int] = {}
        # item_id -> 我们自己启动它的时刻（wall clock），用来分辨"秒退"和"用了一会儿自己关了"
        self.started: dict[str, float] = {}
        # item_id -> (退出码, 退出时间)：我们自己起的进程什么时候没了
        self.exited: dict[str, tuple[int, float]] = {}
        self.last_error: str = ""

    # ---- 启动 ----
    def launch(self, item: Item) -> LaunchResult:
        if not IS_WINDOWS:
            return LaunchResult(False, "这个助手只能在 Windows 上用")

        target = (item.target or "").strip().strip('"')
        if not target:
            return LaunchResult(False, "没填路径")
        self.exited.pop(item.id, None)      # 重新起，旧的退出记录作废
        self.started[item.id] = time.time()

        if item.kind == KIND_URL:
            ok = _shell_open(target, admin=False)
            return LaunchResult(ok, "" if ok else "打不开这个网址")

        path = Path(target)
        if item.kind == KIND_FOLDER:
            if not path.is_dir():
                return LaunchResult(False, f"找不到文件夹：{target}")
            ok = _shell_open(str(path), admin=False)
            return LaunchResult(ok, "" if ok else "打不开这个文件夹")

        if not path.exists():
            return LaunchResult(False, f"找不到文件：{target}")

        show = SW_SHOWMAXIMIZED if item.maximize else (SW_SHOWMINNOACTIVE if item.minimize else SW_SHOWNORMAL)

        if item.admin:
            # 提权只能走外壳，UAC 之后就拿不到句柄了，运行状态靠进程匹配
            ok = _shell_open(str(path), args=item.args, admin=True, cwd=item.workdir, show=show)
            return LaunchResult(ok, "" if ok else "提权窗口被取消了")

        if item.kind == KIND_DOC:
            ok = _shell_open(str(path), cwd=item.workdir, show=show)
            return LaunchResult(ok, "" if ok else "打不开这个文件")

        if path.suffix.lower() == ".lnk":
            # .lnk 不是 PE 可执行文件。以前会先交给 CreateProcess（必然失败），
            # 再走下面 except 的 ShellExecute。更糟的是 ShellExecuteW 会在 Steam、
            # WeGame 这类启动器建立 DDE 通道期间同步等待，直接卡住 Qt 主线程几十秒。
            # 所以整条 launch() 由调用方扔在后台线程里跑（见 app.py 的 run_bg）。
            #
            # 这里原来还额外开了一条 threading.Thread 去调 ShellExecuteW，
            # 然后立刻返回 LaunchResult(True) —— 结果是拿不到的：UAC 被取消、
            # 快捷方式目标没了，界面上照样弹「打开啦」。既然本来就在后台线程，
            # 直接同步调，把真实成败带回去。
            ok = _shell_open(str(path), item.args, False, item.workdir, show)
            return LaunchResult(ok, "" if ok else "快捷方式打不开")

        # exe：自己起进程并握着句柄，之后能精确判断它还在不在
        info, flags = _popen_options(show)
        try:
            proc = subprocess.Popen(
                _argv_of(str(path), item.args),
                cwd=item.workdir or str(path.parent),
                creationflags=flags,
                startupinfo=info,
                close_fds=True,
            )
        except OSError as exc:
            # 有些程序必须走外壳（需要 UAC、关联方式特殊等），退一步试 ShellExecute
            if _shell_open(str(path), args=item.args, cwd=item.workdir, show=show):
                return LaunchResult(True, "已通过系统外壳启动")
            return LaunchResult(False, f"启动失败：{exc}")

        self.handles[item.id] = proc
        self.ours_pid[item.id] = proc.pid
        return LaunchResult(True, pid=proc.pid, tracked=True)

    def adopt(self, item_id: str, pid: int) -> None:
        """接手一个不是我们启动的进程（用户手动开的），好在之后精确关掉。"""
        if not IS_WINDOWS:
            return
        handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_TERMINATE, False, pid)
        if handle:
            self.handles[item_id] = handle
            self.ours_pid[item_id] = pid

    def forget(self, item_id: str) -> None:
        handle = self.handles.pop(item_id, None)
        self.started.pop(item_id, None)
        self.ours_pid.pop(item_id, None)
        self.exited.pop(item_id, None)   # 我们主动关的，不算"自己退出的"
        _close_handle(handle)

    def our_pid(self, item_id: str) -> int:
        """我们自己起的（或接手的）进程还活着就返回它的 pid，否则 0。"""
        pid = self.ours_pid.get(item_id, 0)
        handle = self.handles.get(item_id)
        if pid and handle is not None and _handle_alive(handle):
            return pid
        return 0

    def is_ours_alive(self, item_id: str) -> bool:
        handle = self.handles.get(item_id)
        if handle is None:
            return False
        alive = _handle_alive(handle)
        if not alive:
            # 记下退出这件事：有的程序点开就秒退（要管理员、参数不对、已有实例）
            self.exited[item_id] = (_handle_exit_code(handle), time.time())
            self.handles.pop(item_id, None)
            # adopt() 接手的是 OpenProcess 出来的**裸句柄**，Popen 有 __del__ 帮忙收，
            # 裸句柄没有 —— 以前这里只把它从字典里摘掉，每关一次程序就漏一个内核句柄。
            _close_handle(handle)
        return alive

    def has_handle(self, item_id: str) -> bool:
        return item_id in self.handles

    def started_at(self, item_id: str) -> float | None:
        return self.started.get(item_id)

    def our_exit(self, item_id: str) -> tuple[int, float] | None:
        """我们自己启动的那个进程什么时候退出了（没这回事就返回 None）。"""
        return self.exited.get(item_id)

    def consume_exit(self, item_id: str) -> tuple[int, float] | None:
        """取走退出记录，保证"自己退出了"这件事只报一次。"""
        return self.exited.pop(item_id, None)

    # ---- 关闭 ----
    def close(self, item: Item, pids: list[int], graceful: bool = True) -> str:
        """关闭这个条目相关的进程，返回一句人话。"""
        if not IS_WINDOWS:
            return "只能在 Windows 上关闭程序"
        targets = list(dict.fromkeys(pids))
        if not targets:
            self.forget(item.id)
            return "没有检测到正在运行的进程"

        if graceful:
            for pid in targets:
                _post_close_windows(pid)
            # 等它自己退。原来是 3 秒，而且这段等待跑在 Qt 主线程上——
            # 微信、QQ、Steam 收到 WM_CLOSE 只会缩进托盘，进程根本不退，
            # 于是每次「关掉」都实打实冻住界面 3 秒，最后还把它们强杀了。
            # 现在：等待缩短到 1.2 秒，并且整段搬到后台线程跑（见 app.py）。
            deadline = time.time() + 1.2
            while time.time() < deadline:
                if not any(_pid_alive(p) for p in targets):
                    self.forget(item.id)
                    return "已请求程序退出"
                time.sleep(0.1)

        left = [p for p in targets if _pid_alive(p)]
        for pid in left:
            _terminate(pid)
        self.forget(item.id)
        if graceful:
            return "已温和关闭，剩余进程已结束" if left else "已请求程序退出"
        return "已结束进程"


# ---------------------------------------------------------------- 进程快照

class ProcessIndex:
    """进程快照 + 路径缓存（pid 复用时会用进程名校验）。"""

    def __init__(self) -> None:
        self.procs: list[Proc] = []
        self.by_name: dict[str, list[Proc]] = {}

    def refresh(self, path_names: set[str] | None = None) -> None:
        """刷新进程快照。

        ``path_names`` 给出需要完整路径的进程名时，只查询这些进程的路径。
        快照仍包含全部进程，按进程名检测的条目不受影响；但不必每轮都对数百个
        无关进程调用 OpenProcess / QueryFullProcessImageNameW。
        """
        if not IS_WINDOWS:
            return
        self.procs = _snapshot_processes(path_names)
        by_name: dict[str, list[Proc]] = {}
        for p in self.procs:
            by_name.setdefault(p.name, []).append(p)
        self.by_name = by_name

    def matching(self, item: Item) -> list[Proc]:
        if item.ephemeral or item.match_by == MATCH_NONE:
            return []
        name = item.exe_name
        if not name:
            return []
        found = self.by_name.get(name, [])
        if not found:
            return []
        if item.match_by == MATCH_NAME:
            return list(found)
        want = item.path_key
        if not want:
            return list(found)
        hit = [p for p in found if p.path and p.path == want]
        if hit:
            return hit
        # 快照里的路径理论上是解完联接的真身，但万一两边写法不同（大小写、短名、联接），
        # 再按规范化后的路径比一次；只有名字对得上、路径确实不是同一个的，仍然不算。
        hit = [p for p in found if p.path and canonical_key(p.path) == want]
        if hit:
            return hit
        # 路径读不到（系统权限/被保护进程）时退回按名字，避免明明开着却检测不到
        return [p for p in found if not p.path]


def _snapshot_processes(path_names: set[str] | None = None) -> list[Proc]:
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []
    out: list[Proc] = []
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        first = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        ok = bool(first)
        while ok:
            pid = int(entry.th32ProcessID)
            name = str(entry.szExeFile).lower()
            # 按名字匹配不需要路径；按完整路径的也只会关心配置中的那几个名字。
            path = _cached_path(pid, name) if path_names is None or name in path_names else ""
            out.append(Proc(pid=pid, name=name, path=path,
                            ppid=int(entry.th32ParentProcessID)))
            ok = bool(kernel32.Process32NextW(snap, ctypes.byref(entry)))
    finally:
        kernel32.CloseHandle(snap)
    return out


_path_cache: dict[int, tuple[str, str]] = {}


def _cached_path(pid: int, name: str) -> str:
    cached = _path_cache.get(pid)
    if cached and cached[0] == name:
        return cached[1]
    path = _query_image_path(pid)
    if len(_path_cache) > 4000:
        _path_cache.clear()
    _path_cache[pid] = (name, path)
    return path


def _query_image_path(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(MAX_PATH * 2)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _handle_exit_code(handle) -> int:
    """已经退出的句柄的退出码；拿不到就返回 -1。"""
    try:
        if isinstance(handle, subprocess.Popen):
            return int(handle.returncode if handle.returncode is not None else -1)
        code = wt.DWORD(0)
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return int(code.value)
    except (OSError, ValueError):
        pass
    return -1


def _handle_alive(handle) -> bool:
    if isinstance(handle, subprocess.Popen):
        return handle.poll() is None
    if kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT:
        return True
    code = wt.DWORD(0)
    if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
        return code.value == STILL_ACTIVE
    return False


def _close_handle(handle) -> None:
    if handle is None:
        return
    if isinstance(handle, subprocess.Popen):
        return  # 由 Python 自己回收
    try:
        kernel32.CloseHandle(handle)
    except OSError:
        pass


ERROR_ACCESS_DENIED = 5


def _pid_alive(pid: int) -> bool:
    handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        # 打不开句柄有两种可能：进程已经没了，或者权限不够（管理员进程）
        return kernel32.GetLastError() == ERROR_ACCESS_DENIED
    try:
        code = wt.DWORD(0)
        if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return code.value == STILL_ACTIVE
        return True
    finally:
        kernel32.CloseHandle(handle)


def _terminate(pid: int) -> None:
    handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if handle:
        kernel32.TerminateProcess(handle, 0)
        kernel32.CloseHandle(handle)


EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

SW_SHOW = 5
SW_RESTORE = 9
GW_OWNER = 4
GWL_EXSTYLE = -20
GWL_STYLE = -16
WS_EX_TOOLWINDOW = 0x00000080
WS_CAPTION = 0x00C00000
WS_MAXIMIZE = 0x01000000
# 这些类名的窗口是消息窗、托盘窗、输入法窗，永远不该被当成「主窗口」叫出来。
# 分成「包含就算」和「必须完全相同」两拨：ime 这类短词当子串匹配太容易误伤。
_NOT_MAIN_PARTS = ("messagewindow", "trayicon", "msctfime")
_NOT_MAIN_EXACT = {"ime", "default ime"}


@dataclass
class Win:
    """一个顶层窗口。隐藏的也算 —— 缩进托盘的程序，窗口句柄还在。"""

    hwnd: int
    pid: int
    title: str
    cls: str
    rect: tuple[int, int, int, int]
    visible: bool
    owner: int
    exstyle: int

    @property
    def area(self) -> int:
        left, top, right, bottom = self.rect
        return max(0, right - left) * max(0, bottom - top)


def app_windows(pids) -> list[Win]:
    """这些进程的所有顶层窗口：可见的、缩进托盘的都算。"""
    want = {int(p) for p in pids}
    if not want or not IS_WINDOWS:
        return []
    out: list[Win] = []

    def cb(hwnd, _lparam):
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in want:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 2)
        user32.GetWindowTextW(hwnd, buf, n + 2)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        out.append(Win(
            hwnd=int(hwnd), pid=pid.value, title=buf.value, cls=cls.value,
            rect=(r.left, r.top, r.right, r.bottom),
            visible=bool(user32.IsWindowVisible(hwnd)),
            owner=int(user32.GetWindow(hwnd, GW_OWNER) or 0),
            exstyle=int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE)),
        ))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


def looks_like_main(w: Win) -> bool:
    """像不像「这个程序的主窗口」。

    先按标题 / 类名 / 工具窗样式 / owner 排除掉消息窗和输入法窗。**刻意不看尺寸**：
    窗口缩进托盘之后 GetWindowRect 会缩成一两百像素，按面积卡反而把真窗口筛掉
    —— 微信的主窗口藏在托盘里时就只剩 4108 像素。
    """
    if not w.title.strip():
        return False
    low = w.cls.lower()
    if low in _NOT_MAIN_EXACT:
        return False
    if any(mark in low for mark in _NOT_MAIN_PARTS):
        return False
    if w.exstyle & WS_EX_TOOLWINDOW:
        return False
    if w.owner:
        return False          # 有 owner 的是附属窗口，不是主窗口
    return True


class _FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT),
                ("hwnd", wt.HWND),
                ("dwFlags", wt.DWORD),
                ("uCount", wt.UINT),
                ("dwTimeout", wt.DWORD)]


FLASHW_ALL = 0x00000003
FLASHW_TIMERNOFG = 0x0000000C

HWND_TOP = 0
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002


def _flash_window(hwnd: int) -> None:
    """让任务栏按钮闪几下。只是视觉效果，不发消息、不抢焦点，绝不阻塞。"""
    info = _FLASHWINFO(ctypes.sizeof(_FLASHWINFO), hwnd,
                       FLASHW_ALL | FLASHW_TIMERNOFG, 3, 0)
    try:
        user32.FlashWindowEx(ctypes.byref(info))
    except OSError:
        pass


def _unlock_foreground() -> None:
    """合成一次 Alt 按下再松开。

    系统规定「后台程序不许把窗口提到前台」，但如果用户刚刚按过 Alt，
    这条限制会临时放开。我们替用户"按"一下，投递完立刻返回 ——
    和 AttachThreadInput 不同，它不去等对方线程，所以不会把调用方拖住。
    """
    try:
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    except OSError:
        pass


def _raise_zorder(hwnd: int) -> None:
    """把窗口抬到同层最上面。不改大小位置、不夺焦点、不发消息，不会阻塞。"""
    try:
        user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except OSError:
        pass


def _activate(hwnd: int) -> bool:
    """把窗口提到前台。

    2026-12-07 的事故：这里原来在主线程上直接 AttachThreadInput +
    SetForegroundWindow。这两个调用都会往目标窗口的线程同步发消息 —— 目标一忙
    （微信刚被叫醒那一瞬），奶蛙自己的 Qt 主线程就卡在里面，整只蛙变成
    「未响应」，鼠标点哪都没反应。

    现在有两道保险：
      1. 这段代码只在后台线程跑（见 app.py 的 run_bg），就算真等住也冻不到界面；
      2. 挂接前先用 IsHungAppWindow 体检，对方没在正常处理消息就根本不挂，
         改用「抬 z 序 + 任务栏闪」这种不阻塞的办法。

    顺序：直接抢 → 合成一次 Alt 再抢 → 对方活着才挂接强抢 → 抬 z 序 + 闪任务栏。
    """
    if user32.SetForegroundWindow(hwnd):
        return True

    _unlock_foreground()
    if user32.SetForegroundWindow(hwnd):
        return True

    if not user32.IsHungAppWindow(hwnd):
        fg = int(user32.GetForegroundWindow() or 0)
        if fg:
            fg_tid = int(user32.GetWindowThreadProcessId(fg, None) or 0)
            my_tid = int(kernel32.GetCurrentThreadId())
            if fg_tid and fg_tid != my_tid:
                user32.AttachThreadInput(my_tid, fg_tid, True)
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    user32.AttachThreadInput(my_tid, fg_tid, False)
                if int(user32.GetForegroundWindow() or 0) == hwnd:
                    return True

    try:
        user32.SwitchToThisWindow(hwnd, True)
    except OSError:
        pass
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return True

    _raise_zorder(hwnd)
    _flash_window(hwnd)
    return False


def _main_windows(pids) -> list[Win]:
    return [w for w in app_windows(pids) if looks_like_main(w)]


def _children_of(pids) -> list[int]:
    """这些进程的直属子进程（快照里就带父 pid，不用再开一次 API）。"""
    want = {int(p) for p in pids}
    # 传空集合而不是 None：这里只要 ppid，不需要任何进程的完整路径。
    # 传 None 的话会对快照里每一个进程都去 OpenProcess+查路径，纯白发开销。
    return [p.pid for p in _snapshot_processes(set()) if p.ppid in want]


def main_windows(pids) -> list:
    """这几个进程摆在屏幕上的主窗口。启动器套娃的，顺着儿子进程再找一层。"""
    wins = _main_windows(pids)
    if not wins:
        kids = _children_of(pids)
        if kids:
            wins = _main_windows(kids)
    return wins


def window_state(pids) -> str:
    """它现在摆在哪儿：

    "visible"   在屏幕上（点卡片就该收起来）
    "minimized" 最小化成任务栏一条了（点卡片该还原）
    "hidden"    缩进托盘了，肉眼看不见（点卡片该叫出来）
    "none"      压根没有窗口，收也收不起来（只能关掉）
    """
    if not IS_WINDOWS:
        return "none"
    wins = main_windows(pids)
    if not wins:
        return "none"
    if any(w.visible and not user32.IsIconic(w.hwnd) for w in wins):
        return "visible"
    if any(w.visible for w in wins):
        return "minimized"          # 窗口还在，但是最小化的状态
    return "hidden"


def to_background(pids) -> bool:
    """收起来：最小化到任务栏。**不结束进程**，也不触发程序自己的关闭/保存逻辑。"""
    if not IS_WINDOWS:
        return False
    moved = False
    for w in main_windows(pids):
        if w.visible and not user32.IsIconic(w.hwnd):
            user32.ShowWindow(w.hwnd, SW_MINIMIZE)
            moved = True
    return moved


def restore_window(pids) -> bool:
    """调出来：最小化的还原、缩进托盘的显示，然后提到前面。"""
    if not IS_WINDOWS:
        return False
    wins = main_windows(pids)
    if not wins:
        return False
    best = max(wins, key=lambda w: w.area)
    if user32.IsIconic(best.hwnd):
        user32.ShowWindow(best.hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(best.hwnd, SW_SHOW)
    _activate(best.hwnd)
    return bool(user32.IsWindowVisible(best.hwnd)) and not user32.IsIconic(best.hwnd)


def cycle_window(pids) -> str:
    """点卡片那一下的动作：在「收起来」和「调出来」之间来回切。

    返回 "backgrounded" / "restored" / "none"（没有窗口，收不起来）。
    注意这里**永远不关程序** —— 关程序只走卡片左边那个方框（勾/叉）。
    """
    state = window_state(pids)
    if state == "none":
        return "none"
    if state == "visible":
        return "backgrounded" if to_background(pids) else "none"
    return "restored" if restore_window(pids) else "none"


def bring_to_front(pids) -> bool:
    """进程在跑、但窗口看不见：把它叫出来。

    返回 True 表示「本来是藏着的，这一下叫出来了」。已经有窗口摆在屏幕上就返回
    False —— 调用方据此决定下一步（关程序只走方框，见 app.check_item）。
    """
    if not IS_WINDOWS:
        return False
    if window_state(pids) == "visible":
        return False
    return restore_window(pids)


def _post_close_windows(pid: int) -> int:
    """给该进程的所有顶层窗口发 WM_CLOSE，等于人alt+F4，能触发程序自己的保存逻辑。"""
    sent = 0

    def cb(hwnd, _lparam):
        nonlocal sent
        if not user32.IsWindowVisible(hwnd):
            return True
        wnd_pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wnd_pid))
        if wnd_pid.value == pid:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            sent += 1
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return sent


def _shell_open(path: str, args: str = "", admin: bool = False,
                cwd: str = "", show: int = SW_SHOWNORMAL) -> bool:
    verb = "runas" if admin else "open"
    ret = shell32.ShellExecuteW(None, verb, path, args or None, cwd or None, show)
    # ShellExecuteW 用 >32 表示成功，<=32 是错误码
    return (ret or 0) > 32


def _split_args(args: str) -> list[str]:
    """按 Windows 自己的规矩切参数（CommandLineToArgvW，也就是程序真正看到的那套）。

    以前用 shlex.split(posix=False)，它会把引号**留在 token 里**：

        '--path "C:/My Games/save"'
        -> ['--path', '"C:/My Games/save"']

    再交给 subprocess 时，那个字面引号会被再转义一遍，程序收到的是一个
    **带着引号字符**的路径字符串，带空格的参数全是坏的。
    """
    if not args or not args.strip():
        return []
    if IS_WINDOWS:
        try:
            buf = ctypes.create_unicode_buffer('"naiwa" ' + args)   # 补个假的 argv[0]
            count = ctypes.c_int(0)
            argv = shell32.CommandLineToArgvW(buf, ctypes.byref(count))
            if argv:
                try:
                    parsed = [argv[i] for i in range(1, count.value)]
                finally:
                    kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))
                if parsed:
                    return parsed
        except (OSError, ValueError):
            pass
    return args.split()


def _argv_of(exe: str, args: str) -> list[str]:
    extra = _split_args(args)

    if Path(exe).suffix.lower() in (".bat", ".cmd"):
        # CreateProcess 不能直接跑批处理，套一层 cmd；句柄活在批处理期间
        comspec = os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe")
        return [comspec, "/d", "/c", exe, *extra]
    return [exe, *extra]


def _popen_options(show: int) -> tuple[subprocess.STARTUPINFO, int]:
    info = subprocess.STARTUPINFO()
    flags = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    if show != SW_SHOWNORMAL:
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # type: ignore[attr-defined]
        info.wShowWindow = show
    return info, flags


# ---------------------------------------------------------------- 路径解析

_SHORTCUT_PS = (
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:NAIWA_LNK);"
    "$t=$s.TargetPath; if($t){Write-Output ($t + '|' + $s.Arguments + '|' + $s.WorkingDirectory)}"
)

_doc_assoc_cache: dict[str, str] = {}


def resolve_target(target: str) -> tuple[str, str, str]:
    """把 .lnk 之类解析成真正的 exe。返回 (exe路径, 附加参数, 工作目录)。"""
    path = Path(target)
    if path.suffix.lower() != ".lnk":
        return (str(path), "", "") if path.suffix.lower() == ".exe" else ("", "", "")
    resolved = _resolve_shortcut(path)
    return resolved


_lnk_cache: dict[tuple[str, int, int], tuple[str, str, str]] = {}


def _resolve_shortcut(lnk: Path) -> tuple[str, str, str]:
    """解析 .lnk，带缓存。

    以前每次都**在界面线程上**拉一个 powershell 进程去问 WScript.Shell：冷启动
    几百毫秒到一两秒。而「添加启动项」那个路径框每敲一个字符都会触发检测，
    敲到 `.lnk` 结尾就开始一个字一个 PowerShell —— 机器本来就紧张的时候，
    这就是活生生的「未响应」。现在直接读 .lnk 二进制（MS-SHLLINK 是公开格式），
    微秒级；真解析不出来（网络快捷方式之类）才退回 PowerShell。
    """
    if not IS_WINDOWS:
        return ("", "", "")
    key: tuple[str, int, int] | None
    try:
        st = lnk.stat()
        key = (str(lnk).lower(), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        key = None
    if key is not None:
        hit = _lnk_cache.get(key)
        if hit is not None:
            return hit
    result = _read_lnk(lnk) or _resolve_shortcut_slow(lnk)
    if key is not None:
        if len(_lnk_cache) > 300:
            _lnk_cache.clear()
        _lnk_cache[key] = result
    return result


def _read_lnk(lnk: Path) -> tuple[str, str, str]:
    """直接解 MS-SHLLINK，返回 (目标, 参数, 工作目录)。

    只覆盖「指向本地文件的普通快捷方式」这一类（桌面上的游戏、软件都是这种）。
    解不出来就返回空串，交给 PowerShell 兜底 —— 别为了快把错的路径塞出去。
    """
    try:
        blob = lnk.read_bytes()
    except OSError:
        return ("", "", "")
    if len(blob) < 0x4C or struct.unpack_from("<I", blob, 0)[0] != 0x4C:
        return ("", "", "")
    flags = struct.unpack_from("<I", blob, 0x14)[0]
    pos = 0x4C

    if flags & 0x00000001:                        # HasLinkTargetIDList
        if pos + 2 > len(blob):
            return ("", "", "")
        pos += 2 + struct.unpack_from("<H", blob, pos)[0]

    target = ""
    if flags & 0x00000002:                        # HasLinkInfo
        start = pos
        if start + 0x1C > len(blob):
            return ("", "", "")
        size, header, info_flags = struct.unpack_from("<III", blob, start)
        if size < 0x1C or start + size > len(blob):
            return ("", "", "")
        end = start + size
        if info_flags & 0x00000001:               # VolumeIDAndLocalBasePath
            local_off = struct.unpack_from("<I", blob, start + 0x10)[0]
            uni_off = (struct.unpack_from("<I", blob, start + 0x18)[0]
                       if header >= 0x24 else 0)
            if uni_off and start + uni_off < end:
                target = _lnk_utf16z(blob, start + uni_off, end)
            if not target and local_off and start + local_off < end:
                target = _lnk_ansiz(blob, start + local_off, end)
        pos = end

    # StringData：Name / RelativePath / WorkingDir / Arguments / IconLocation
    wide = bool(flags & 0x00000080)               # IsUnicode
    values: dict[int, str] = {}
    for mask in (0x04, 0x08, 0x10, 0x20, 0x40):
        if not (flags & mask):
            continue
        if pos + 2 > len(blob):
            break
        count = struct.unpack_from("<H", blob, pos)[0]
        pos += 2
        size = count * 2 if wide else count
        if pos + size > len(blob):
            break
        raw = blob[pos:pos + size]
        pos += size
        values[mask] = (raw.decode("utf-16-le", "replace") if wide
                        else raw.decode("mbcs", "replace"))

    target = os.path.expandvars(target.strip())
    workdir = os.path.expandvars(values.get(0x10, "").strip())
    args = values.get(0x20, "").strip()
    if not target or not os.path.isfile(target):
        return ("", "", "")                       # 让调用方退回 PowerShell
    return (target, args, workdir)


def _lnk_utf16z(blob: bytes, start: int, end: int) -> str:
    chunk = blob[start:end]
    out: list[bytes] = []
    for i in range(0, len(chunk) - 1, 2):
        pair = chunk[i:i + 2]
        if pair == b"\x00\x00":
            break
        out.append(pair)
    return b"".join(out).decode("utf-16-le", "replace")


def _lnk_ansiz(blob: bytes, start: int, end: int) -> str:
    chunk = blob[start:end]
    stop = chunk.find(b"\x00")
    if stop < 0:
        return ""
    return chunk[:stop].decode("mbcs", "replace")


def _resolve_shortcut_slow(lnk: Path) -> tuple[str, str, str]:
    """兜底：拉 PowerShell 问 WScript.Shell。慢，但什么都能解。"""
    try:
        env = dict(os.environ, NAIWA_LNK=str(lnk))
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _SHORTCUT_PS],
            capture_output=True, timeout=15, env=env,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        # 别用 text=True：PowerShell 5.1 往管道里写的是控制台编码（中文机器上是
        # GBK），按 UTF-8 解会在读线程里抛 UnicodeDecodeError，subprocess 于是
        # 只返回空 stdout —— 目标带中文的快捷方式全部被静默当成"解析不出来"。
        text = _decode_console(out.stdout)
        for line in text.strip().splitlines():
            if "|" in line:
                exe, args, workdir = line.split("|", 2)
                if exe.strip():
                    return exe.strip(), args.strip(), workdir.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ("", "", "")


def _decode_console(raw: bytes | None) -> str:
    """控制台输出解码：先试 UTF-8，再退回本机 ANSI（cp936 / mbcs）。"""
    if not raw:
        return ""
    for codec in ("utf-8", "mbcs"):
        try:
            return raw.decode(codec)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


def guess_kind(target: str) -> str:
    t = str(target or "").strip()
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", t):
        return KIND_URL
    path = Path(t.rstrip('"'))
    if path.is_dir():
        return KIND_FOLDER
    if path.suffix.lower() in (".exe", ".bat", ".cmd", ".com"):
        return KIND_EXE
    if path.suffix.lower() == ".lnk":
        return KIND_EXE
    return KIND_DOC


def default_exe_for_doc(target: str) -> str:
    """文档类条目：从文件关联里猜默认程序，用于检测它开没开。"""
    import winreg

    ext = Path(target).suffix.lower()
    if not ext or ext not in (".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf",
                              ".txt", ".md", ".psd", ".ai", ".mp4", ".mkv", ".mp3",
                              ".unity", ".blend", ".ps1", ".py", ".java"):
        return ""
    if ext in _doc_assoc_cache:
        return _doc_assoc_cache[ext]
    exe = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ext) as key:
            prog, _ = winreg.QueryValueEx(key, "")
        if prog:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog}\shell\open\command") as key:
                cmd, _ = winreg.QueryValueEx(key, "")
            exe = _exe_from_command(str(cmd))
    except OSError:
        exe = ""
    _doc_assoc_cache[ext] = exe
    return exe


def _exe_from_command(cmd: str) -> str:
    cmd = cmd.strip()
    if cmd.startswith('"'):
        m = re.match(r'"([^"]+)"', cmd)
        cand = m.group(1) if m else ""
    else:
        cand = cmd.split(" ")[0]
    cand = cand.strip('"').strip("'")
    if cand.lower().endswith(".exe") and Path(cand).exists():
        return cand
    m = re.search(r"([A-Za-z]:\\[^\"']*.exe)", cmd, re.IGNORECASE)
    if m and Path(m.group(1)).exists():
        return m.group(1)
    return ""


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD),
                ("rcMonitor", wt.RECT),
                ("rcWork", wt.RECT),
                ("dwFlags", wt.DWORD)]


def foreground_hwnd() -> int:
    """当前前台窗口的句柄（没有就是 0）。"""
    if not IS_WINDOWS:
        return 0
    return int(user32.GetForegroundWindow() or 0)


def fullscreen_rect_in_front(skip_hwnds: set[int] = frozenset(),
                             hwnd: int | None = None) -> tuple[int, int, int, int] | None:
    """前台窗口是不是铺满了一整块屏幕；是就把那块屏的矩形（l, t, r, b）给出来。

    奶蛙靠这个判断「有人在玩游戏」，然后收起自己、停掉动画和检测。8 像素的容差
    是给 DWM 的隐形边框和任务栏留的；铺满但不含容差内像素的（最大化了的浏览器，
    底下还露着任务栏）不算。

    另外两处必须排除，否则奶蛙会莫名其妙消失：
      · 最小化 / 不可见的窗口——它们的 GetWindowRect 还留在原位，看着像全屏；
      · 「带标题栏的最大化窗口」——任务栏设成自动隐藏时，最大化的记事本、浏览器
        也铺满整块屏，但那是普通窗口，不是游戏。

    hwnd 留空就读真正的前台窗口；测试可以注入一个句柄，省得去抢焦点。
    """
    if not IS_WINDOWS:
        return None
    h = hwnd if hwnd is not None else user32.GetForegroundWindow()
    if not h:
        return None
    h = int(h)
    if h in skip_hwnds:
        return None
    if not user32.IsWindowVisible(h) or user32.IsIconic(h):
        return None
    style = int(user32.GetWindowLongW(h, GWL_STYLE))
    if style & WS_MAXIMIZE and style & WS_CAPTION:
        return None
    mon = user32.MonitorFromWindow(h, 2)          # MONITOR_DEFAULTTONEAREST
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return None
    r = wt.RECT()
    if not user32.GetWindowRect(h, ctypes.byref(r)):
        return None
    m = mi.rcMonitor
    tol = 8
    if (r.left <= m.left + tol and r.top <= m.top + tol
            and r.right >= m.right - tol and r.bottom >= m.bottom - tol):
        return (m.left, m.top, m.right, m.bottom)
    return None


def fullscreen_in_front(skip_hwnds: set[int] = frozenset(), hwnd: int | None = None) -> bool:
    """前台是不是有全屏应用（独占全屏、无边框全屏都算）。"""
    return fullscreen_rect_in_front(skip_hwnds, hwnd) is not None


def window_overlaps(hwnd: int, rect: tuple[int, int, int, int]) -> bool:
    """窗口和一块屏幕矩形有没有交集。

    用 Win32 自己的 GetWindowRect 比，不拿 Qt 的 geometry：Qt 给的是逻辑像素，
    150% 缩放下和屏幕的物理像素差 1.5 倍，混着算会得出「在副屏上」这种错结论。
    """
    if not IS_WINDOWS or not hwnd:
        return False
    r = wt.RECT()
    if not user32.GetWindowRect(int(hwnd), ctypes.byref(r)):
        return False
    left, top, right, bottom = rect
    return not (r.right <= left or r.left >= right or r.bottom <= top or r.top >= bottom)
