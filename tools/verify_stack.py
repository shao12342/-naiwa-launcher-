"""真窗口验证：面板是常驻置顶的，别的窗口会不会被它压在底下？

三件事：
  [A] 从面板点「＋」，添加对话框必须露在面板上面（曾经弹了但看不见）
  [B] 对话框里点「浏览…」，Windows 的文件选择框也得露出来
  [C] 面板开着拖奶蛙，面板要跟着走（曾经原地不动）

会把窗口真弹到桌面上，两三秒就收，跑之前先把桌面上的奶蛙退掉。
"""

from __future__ import annotations

import ctypes as ct
import os
import shutil
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 数据目录换到临时目录：这个脚本会真起 NaiwaApp、拖动奶蛙、最后 quit()，
# 而 quit() 会 store.save()。它以前直接写用户真实的 data\ —— 一次「看起来只是
# 验了个 z 序」的运行，就把列表和奶蛙的位置留在测试状态里了。
SCRATCH_DATA = Path(r"C:\gcc_temp\naiwa_stack_data")
SCRATCH_DATA.mkdir(parents=True, exist_ok=True)
_src = ROOT / "data"
for _name in ("config.json", "state.json"):
    if (_src / _name).exists():
        shutil.copy(_src / _name, SCRATCH_DATA / _name)
os.environ["NAIWA_DATA"] = str(SCRATCH_DATA)

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from naiwa import APP_NAME
from naiwa.config import MATCH_PATH, Item
from naiwa.panel import Panel
from naiwa.dialogs import ItemDialog

user32 = ct.windll.user32
EnumWindows = ct.windll.user32.EnumWindows
EnumWindowsProc = ct.WINFUNCTYPE(ct.c_bool, ct.c_void_p, ct.c_void_p)
GetWindowTextW = user32.GetWindowTextW
GetWindowTextLengthW = user32.GetWindowTextLengthW
IsWindowVisible = user32.IsWindowVisible
GetWindowLongW = user32.GetWindowLongW
GWL_EXSTYLE = -20
TOPMOST = 0x00000008

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail else ""))


def top_windows(include_hidden: bool = False) -> list[dict]:
    """按 Z 序从上到下列出所有顶层窗口（EnumWindows 就是这个顺序）。"""
    out: list[dict] = []

    def cb(hwnd, _lparam):
        if not IsWindowVisible(hwnd) and not include_hidden:
            return True
        n = GetWindowTextLengthW(hwnd)
        buf = ct.create_unicode_buffer(n + 1)
        GetWindowTextW(hwnd, buf, n + 1)
        cls = ct.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if not buf.value and not include_hidden:
            return True
        out.append({"hwnd": hwnd, "title": buf.value, "class": cls.value,
                    "topmost": bool(GetWindowLongW(hwnd, GWL_EXSTYLE) & TOPMOST)})
        return True

    EnumWindows(EnumWindowsProc(cb), 0)
    return out


def find(title: str) -> dict | None:
    for w in top_windows():
        if title in w["title"]:
            return w
    return None


def above(a: dict, b: dict) -> bool:
    """a 在 b 上面吗（Z 序更靠前）。"""
    titles = [w["hwnd"] for w in top_windows()]
    return titles.index(a["hwnd"]) < titles.index(b["hwnd"])


def pump(app: QApplication, ms: int) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def main() -> int:
    app = QApplication(sys.argv)
    # 面板自己没设标题，窗口名来自 applicationDisplayName（真程序里是 NaiwaApp 设的），
    # 这里照抄一遍，否则按标题找窗口会找不到。
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    screen = app.primaryScreen().availableGeometry()

    panel = Panel()
    panel.rebuild([Item.new("Steam", r"D:\new\Steam.exe", exe_path=r"D:\new\Steam.exe",
                            match_by=MATCH_PATH)])
    panel.show()
    panel.place_near(QRect(screen.left() + 200, screen.top() + 200, 240, 272), screen)
    pump(app, 600)

    panel_w = find(APP_NAME)
    check("面板站出来了，而且是置顶窗口", panel_w is not None and panel_w["topmost"],
          str(panel_w))

    print("\n[A] 添加对话框 vs 面板")
    dlg = ItemDialog(None, panel)
    dlg.show()
    pump(app, 900)
    add_w = find("添加启动项")
    check("添加对话框真的出现在窗口列表里", add_w is not None, str(add_w))
    if add_w and panel_w:
        check("它带着置顶标志（面板是置顶的，不带就被压住）", add_w["topmost"], str(add_w))
        check("它排在面板上面（看得见，不是弹了个寂寞）", above(add_w, panel_w),
              f"对话框 {add_w['hwnd']} 面板 {panel_w['hwnd']}")
    dlg.close()
    pump(app, 300)

    print("\n[B] Windows 原生文件选择框 vs 面板")
    if "--picker" not in sys.argv:
        # 这段会在桌面上弹一个真的系统模态文件框（约 2.5 秒后自动关）。
        # 默认关掉：别在用户干活的时候抢桌面。要验就加 --picker，并且先打招呼。
        print("  跳过：加 --picker 才会弹真的文件选择框（跑之前我会先跟你说一声）")
    else:
        # 原生文件框跑自己的模态循环，Qt 的定时器未必进得去，所以另开一个线程
        # 在 2.5 秒后清点桌面窗口、把文件框关掉， exec() 才会返回。
        seen: dict = {}

        def watch() -> None:
            time.sleep(2.5)
            wins = top_windows()
            seen["wins"] = wins
            for w in wins:
                if w["class"] == "#32770":
                    seen["hwnd"] = w["hwnd"]
                    user32.PostMessageW(w["hwnd"], 0x0010, 0, 0)   # WM_CLOSE
                    break

        fd = QFileDialog(panel, "选一个程序", str(ROOT), "程序 (*.exe *.lnk)")
        fd.setFileMode(QFileDialog.FileMode.ExistingFile)
        fd.setOption(QFileDialog.Option.DontUseNativeDialog, False)
        threading.Thread(target=watch, daemon=True).start()
        fd.exec()
        wins = seen.get("wins", [])
        picker = next((w for w in wins if w["hwnd"] == seen.get("hwnd")), None)
        check("文件选择框弹出来了（类名 #32770）", picker is not None,
              str(picker) if picker else "桌面上有：" + " | ".join(
                  f"{w['title'] or '无名'}/{w['class']}" for w in wins[:8]))
        if picker and panel_w:
            # 它是系统窗口，不归 Qt 管，只能看它有没有排在置顶面板前面
            order = [w["hwnd"] for w in wins]
            check("文件选择框排在面板上面（不然就被面板盖住）",
                  order.index(picker["hwnd"]) < order.index(panel_w["hwnd"]),
                  f"文件框 topmost={picker['topmost']} 索引 {order.index(picker['hwnd'])}，"
                  f"面板索引 {order.index(panel_w['hwnd'])}")
    panel.close()
    pump(app, 300)

    print("\n[C] 面板开着拖奶蛙")
    from naiwa.app import NaiwaApp

    naiwa = NaiwaApp(app)
    naiwa.show_panel(True)
    pump(app, 500)
    g0 = naiwa.pet.geometry()
    p0 = naiwa.panel.geometry()
    check("面板在奶蛙旁边", abs(p0.left() - g0.right()) < 40 or abs(p0.right() - g0.left()) < 40,
          f"奶蛙 {g0.getRect()} 面板 {p0.getRect()}")

    naiwa.pet.move(max(0, g0.x() - 500), max(0, g0.y() - 260))
    pump(app, 400)                      # 跟随时用了 singleShot(0)，得让事件循环走一圈
    g1 = naiwa.pet.geometry()
    p1 = naiwa.panel.geometry()
    check("拖完之后面板挪窝了", p1.getRect() != p0.getRect(), f"{p0.getRect()} -> {p1.getRect()}")
    gap_ok = abs(p1.left() - g1.right()) < 40 or abs(p1.right() - g1.left()) < 40
    check("而且仍然紧贴奶蛙", gap_ok, f"奶蛙 {g1.getRect()} 面板 {p1.getRect()}")

    naiwa.pet.move(g0.topLeft())
    pump(app, 400)
    check("拖回原地面板也跟回来", naiwa.panel.geometry().getRect() == p0.getRect(),
          f"{naiwa.panel.geometry().getRect()} 应为 {p0.getRect()}")

    print("\n[D] 全屏应用在前台时给游戏让路")
    from naiwa import proclaunch as pl
    from naiwa.proclaunch import fullscreen_in_front

    check("平时不算全屏", fullscreen_in_front() is False)

    # 舞台窗口只建句柄、不 show：不抢焦点、不挡屏幕。
    # 守卫读哪个窗口算前台，用注入的方式喂进去（真机上就是 GetForegroundWindow）。
    stage = QWidget()
    stage.resize(400, 300)
    stage.move(120, 120)
    stage_win = int(stage.winId())
    check("没铺满的窗口不算全屏", fullscreen_in_front(set(), stage_win) is False)

    # 只有「真的显示着」的窗口才算全屏：最小化、或者压根没 show 的窗口，
    # GetWindowRect 还留着全屏时的坐标，照着算会把奶蛙无故收起来。
    # 所以这里真 show 一个铺满屏幕的窗口，但它是无边框 + Tool + 不发焦点 +
    # 鼠标穿透 + 全透明：看不见也点不到，只是让 Win32 认它「可见」。
    full = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
    full.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    full.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    full.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    full.setGeometry(app.primaryScreen().geometry())
    full.show()
    pump(app, 200)
    full_win = int(full.winId())
    check("铺满整块屏幕的无边框窗口被认出来", fullscreen_in_front(set(), full_win) is True,
          f"full={full_win}")

    # 没 show 的窗口坐标也是全屏，但它不在屏幕上，不该算
    ghost = QWidget()
    ghost.setGeometry(app.primaryScreen().geometry())
    check("没显示出来的窗口不算全屏", fullscreen_in_front(set(), int(ghost.winId())) is False)
    ghost.deleteLater()

    naiwa._foreground_hwnd = lambda: full_win      # 注入：守卫把这窗口当前台
    pump(app, 2600)          # 守卫 300ms 一跳，连中两次才动手
    check("守卫停了检测", not naiwa.tracker._timer.isActive())
    check("守卫停了动画", not naiwa.pet._tick.isActive())
    check("全屏压着奶蛙时奶蛙收起来了（不跟游戏抢 z 序）", not naiwa.pet.isVisible())
    check("面板也跟着收起来（它同样是置顶窗口）", not naiwa.panel.isVisible())

    naiwa._foreground_hwnd = pl.foreground_hwnd   # 还原成读真前台
    pump(app, 1600)
    check("离开全屏后检测恢复", naiwa.tracker._timer.isActive())
    check("动画也恢复", naiwa.pet._tick.isActive())
    check("奶蛙也回来了", naiwa.pet.isVisible())
    stage.deleteLater()
    full.deleteLater()

    naiwa.quit()
    pump(app, 300)

    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：" + "、".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
