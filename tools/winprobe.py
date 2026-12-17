"""验收脚本共用的 Windows 小工具：找进程、找窗口、模拟点击、清场。

窗口枚举、鼠标消息这些 ctypes 细节只写在这里一份。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from naiwa.proclaunch import _post_close_windows, _snapshot_processes, _terminate  # noqa: E402

EXE_NAME = "奶蛙启动台.exe"

WM_LBUTTONDOWN, WM_LBUTTONUP, WM_CLOSE = 0x0201, 0x0202, 0x0010
MK_LBUTTON = 0x0001
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x0008

user32 = ctypes.windll.user32
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.PostMessageW.restype = wt.BOOL
user32.PostMessageW.argtypes = [wt.HWND, ctypes.c_uint, wt.WPARAM, wt.LPARAM]
_enum_cb = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

# 鼠标消息里的坐标是物理像素，本进程也得按物理像素看窗口，不然点歪
if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
    user32.SetProcessDPIAware()

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail else ""))
    return bool(ok)


def report(title: str = "结果") -> int:
    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{title}：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：" + "、".join(failed))
        return 1
    return 0


def windows_of(pids: set[int]) -> list[dict]:
    """这些 pid 的可见顶层窗口，带标题、物理像素矩形、扩展样式。"""
    out: list[dict] = []

    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        out.append({"hwnd": hwnd, "pid": pid.value, "title": buf.value,
                    "rect": (r.left, r.top, r.right, r.bottom),
                    "ex": user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF})
        return True

    user32.EnumWindows(_enum_cb(cb), 0)
    return out


def naiwa_pids(only_exe: bool = False) -> list[int]:
    """所有奶蛙进程：打包版、脚本版（pythonw + 本项目路径）都算。"""
    found = []
    for p in _snapshot_processes():
        if p.name == EXE_NAME or (not only_exe and ("naiwa" in p.name
                or (p.name == "pythonw.exe" and "naiwa_launcher" in p.path))):
            found.append(p.pid)
    return found


def find_pet_window(pids: set[int] | None = None) -> tuple[int | None, dict | None, list[int]]:
    ids = naiwa_pids() if pids is None else sorted(pids)
    for w in windows_of(set(ids)):
        if "奶蛙" in w["title"]:
            return w["pid"], w, ids
    return (ids[0] if ids else None), None, ids


def wait_pet_window(known: set[int] | None = None, timeout: float = 30.0,
                    only_exe: bool = False) -> tuple[dict | None, list[int], float]:
    """等奶蛙出现。known 是启动前就存在的 pid，传了就只有「新起的」才算。"""
    start = time.time()
    deadline = start + timeout
    while time.time() < deadline:
        time.sleep(1.0)
        ids = naiwa_pids(only_exe=only_exe)
        fresh = set(ids) if known is None else set(ids) - known
        if not fresh:
            continue
        for w in windows_of(fresh):
            if "奶蛙" in w["title"]:
                return w, ids, time.time() - start
    return None, naiwa_pids(only_exe=only_exe), time.time() - start


def click(hwnd: int, x: int, y: int) -> None:
    """往窗口的 (x, y) 物理像素坐标按一次左键。"""
    lparam = (y << 16) | (x & 0xFFFF)
    user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
    time.sleep(0.15)
    user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam)


def close_window(hwnd: int) -> None:
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def belly_of(rect: tuple[int, int, int, int]) -> tuple[int, int]:
    """肚子的位置：水平居中，竖直 62%。"""
    left, top, right, bottom = rect
    return (left + right) // 2, top + int((bottom - top) * 0.62)


def close_all_naiwa() -> None:
    """先好声好气关窗，赖着不走的再结束。"""
    for pid in naiwa_pids():
        _post_close_windows(pid)
    time.sleep(1.5)
    for pid in naiwa_pids():
        _terminate(pid)
    time.sleep(0.5)
