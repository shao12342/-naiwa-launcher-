"""桌面上的真人版演示：新面板长什么样 + 添加对话框露不露得出来。

跑的是真程序（读你真实的 data/config.json），窗口真弹在桌面上，截图也是真桌面。
坐标一律用 Qt 的逻辑坐标乘 DPR 换算，不再靠外部点像素猜。
跑之前会把桌面上的奶蛙换成这一个。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QApplication  # noqa: E402

from naiwa.app import NaiwaApp  # noqa: E402
from naiwa.dialogs import ItemDialog  # noqa: E402
from tools.winprobe import close_all_naiwa  # noqa: E402

OUT = ROOT / "tools"


def g(r) -> tuple:
    """Qt 的 getRect() 是 (x, y, 宽, 高)，裁图要的是四条边界。"""
    return (r.x(), r.y(), r.x() + r.width(), r.y() + r.height())


def pump(app: QApplication, ms: int) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def shot(app: QApplication, out: Path, rects: list[tuple]) -> None:
    """截真桌面，按逻辑矩形并集裁一块。"""
    screen = app.primaryScreen()
    img = screen.grabWindow(0).toImage()
    sx = img.width() / max(1, screen.geometry().width())      # 逻辑 -> 物理
    xs = [r[0] for r in rects] + [r[2] for r in rects]
    ys = [r[1] for r in rects] + [r[3] for r in rects]
    pad = int(20 * sx)
    x = max(0, int(min(xs) * sx) - pad)
    y = max(0, int(min(ys) * sx) - pad)
    w = min(img.width() - x, int((max(xs) - min(xs)) * sx) + 2 * pad)
    h = min(img.height() - y, int((max(ys) - min(ys)) * sx) + 2 * pad)
    img.copy(x, y, w, h).save(str(out), "PNG")
    print(f"  已保存 {out.name}  {w}x{h}px  （DPR {sx:.2f}）")


def main() -> int:
    close_all_naiwa()
    app = QApplication(sys.argv)
    naiwa = NaiwaApp(app)
    naiwa.pet.move(120, 120)          # 挪到左上角，别挡住你桌面右下角的东西
    pump(app, 400)
    naiwa.show_panel(True)
    pump(app, 900)

    names = [c.item.name for c in naiwa.panel.cards.values()]
    print("面板里的条目:", names)
    print("面板几何:", naiwa.panel.geometry().getRect(),
          " 奶蛙:", naiwa.pet.geometry().getRect())
    shot(app, OUT / "demo_panel.png",
         [g(naiwa.panel.geometry()), g(naiwa.pet.geometry())])

    # 添加对话框：和点「＋」时同一个类、同一个父窗口（面板），只是用 show 不用 exec，
    # 不然模态循环卡住，我没法在同一时刻截图。
    dlg = ItemDialog(None, naiwa.panel)
    dlg.show()
    pump(app, 900)
    shot(app, OUT / "demo_dialog.png",
         [g(dlg.geometry()), g(naiwa.panel.geometry())])
    print("对话框几何:", dlg.geometry().getRect())
    dlg.close()

    QTimer.singleShot(0, naiwa.quit)
    pump(app, 600)
    # quit() 会把 (120,120) 这个演示位置记进 state.json，抹掉，让奶蛙下次回到默认右下角
    pos_file = ROOT / "data" / "state.json"
    if pos_file.exists():
        pos_file.unlink()
        print("演示位置已抹掉，下次启动站回默认角落")
    print("已退出，桌面上不留窗口")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
