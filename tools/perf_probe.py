"""量一量奶蛙自己到底吃多少：扫描一轮多少钱、待机时 25fps 重绘吃多少 CPU。

[A] 进程快照 + 7 个条目的匹配，跑 10 轮各花多少毫秒
[B] 真窗口真合成下，奶蛙待机 10 秒：动画定时器开着 vs 关掉，各吃多少 CPU
    （用 GetProcessTimes 数自己这个进程的核·秒，不靠任务管理器观感）
"""

from __future__ import annotations

import ctypes as ct
import ctypes.wintypes as wt
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from naiwa.config import Store  # noqa: E402
from naiwa.pet import PetWindow  # noqa: E402
from naiwa.proclaunch import ProcessIndex  # noqa: E402

k32 = ct.windll.kernel32
# 不声明的话 GetCurrentProcess 的伪句柄会被截成 int，GetProcessTimes 直接失败读回 0
k32.GetCurrentProcess.restype = ct.c_void_p
k32.GetCurrentProcess.argtypes = []
k32.GetProcessTimes.restype = wt.BOOL
k32.GetProcessTimes.argtypes = [ct.c_void_p] + [ct.POINTER(ct.c_ulonglong)] * 4


def cpu_ms() -> float:
    """本进程累计 CPU（用户态+内核态），毫秒。"""
    c, e, k, u = (ct.c_ulonglong(0) for _ in range(4))
    ok = k32.GetProcessTimes(k32.GetCurrentProcess(), ct.byref(c), ct.byref(e), ct.byref(k), ct.byref(u))
    if not ok:
        raise ct.WinError(ct.get_last_error())
    return (u.value + k.value) / 10000.0


def pump(app: QApplication, seconds: float) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def timed(fn, n: int) -> tuple[float, float]:
    ts = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000)
    ts.sort()
    return ts[len(ts) // 2], ts[-1]


def main() -> int:
    store = Store()
    store.load()
    print(f"条目 {len(store.items)} 个，poll_ms={store.settings.poll_ms}")

    print("\n[A] 每轮扫描多少钱（10 轮，中位 / 最差）")
    idx = ProcessIndex()
    snap_med, snap_worst = timed(idx.refresh, 10)
    print(f"  进程快照          {snap_med:6.1f} ms / {snap_worst:6.1f} ms")
    items = [it for it in store.items if not it.ephemeral]
    match_med, match_worst = timed(lambda: [idx.matching(it) for it in items], 10)
    print(f"  {len(items)} 个条目匹配   {match_med:6.1f} ms / {match_worst:6.1f} ms")
    print(f"  => 每 {store.settings.poll_ms} ms 一轮，占单核约 "
          f"{(snap_med + match_med) / store.settings.poll_ms * 100:.2f}%")

    app = QApplication(sys.argv)
    pet = PetWindow(scale=1.0)
    pet.move(200, 200)
    pet.show()
    pump(app, 1.5)

    print("\n[B] 待机 CPU（真窗口、真合成，各 10 秒）")
    print(f"  窗口 {pet.width()}x{pet.height()}（逻辑），DPR {app.primaryScreen().devicePixelRatio()}")
    t0 = cpu_ms()
    pump(app, 10.0)
    on = cpu_ms() - t0
    pet._tick.stop()
    pump(app, 0.6)
    t0 = cpu_ms()
    pump(app, 10.0)
    off = cpu_ms() - t0
    pet.close()
    pump(app, 0.3)

    for name, ms in (("动画 40ms 开着", on), ("动画关掉", off)):
        print(f"  {name:14s} {ms / 1000:6.2f} 核·秒 / 10 秒  =  {ms / 1000 / 10 * 100:5.1f}% 单核")
    print(f"  差别：{(on - off) / 1000:.2f} 核·秒，约 {((on - off) / max(on, 1)) * 100:.0f}% 的待机开销是动画")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
