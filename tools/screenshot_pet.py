"""截一张桌面图，把奶蛙所在区域裁出来存成 tools/desktop_crop.png，用来肉眼确认它真的站在桌上。

奶蛙是分层透明窗口，PowerShell 的 CopyFromScreen 坐标空间跟它不一致，所以这里用 Qt 自己截。
"""
import ctypes
import ctypes.wintypes as wt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

user32 = ctypes.windll.user32
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
boxes = []


def cb(hwnd, lp):
    if not user32.IsWindowVisible(hwnd):
        return True
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    if "奶蛙" in buf.value:
        r = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        boxes.append((r.left, r.top, r.right, r.bottom))
    return True


user32.EnumWindows(EnumProc(cb), 0)
app = QApplication([])
screen = app.primaryScreen()
img = screen.grabWindow(0).toImage()
print(f"桌面 {img.width()}x{img.height()}，奶蛙窗口（虚拟坐标）{boxes}")
if not boxes:
    print("桌面上没找到奶蛙——它可能退出了，双击 启动奶蛙.bat")
    raise SystemExit(1)

sx = img.width() / max(1, screen.geometry().width())
left, top, right, bottom = boxes[0]
x, y = int(left * sx), int(top * sx)
w, h = int((right - left) * sx), int((bottom - top) * sx)
pad = 90
crop = img.copy(max(0, x - pad), max(0, y - pad),
                min(img.width() - max(0, x - pad), w + 2 * pad),
                min(img.height() - max(0, y - pad), h + 2 * pad))
out = ROOT / "tools" / "desktop_crop.png"
crop.save(str(out), "PNG")
print(f"已保存 {out}")
