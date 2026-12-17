"""把素材合成到棋盘格背景上，方便检查透明边缘是否有品红残留。"""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QBrush

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def main() -> None:
    app = QGuiApplication([])  # noqa: F841
    files = ["pet_idle.png", "pet_wave.png"]
    cell = 32
    W, H = 512 * 2 + 40, 512 + 40
    out = QImage(W, H, QImage.Format.Format_ARGB32)
    p = QPainter(out)
    # 棋盘格
    for y in range(0, H, cell):
        for x in range(0, W, cell):
            c = QColor("#FFFFFF") if ((x // cell + y // cell) % 2 == 0) else QColor("#BFBFBF")
            p.fillRect(x, y, cell, cell, c)
    p.end()

    for i, name in enumerate(files):
        img = QImage(str(ASSETS / name))
        if img.isNull():
            print("missing", name)
            continue
        painter = QPainter(out)
        painter.drawImage(20 + i * (512 + 20), 20, img)
        painter.end()
    out.save(str(ROOT / "tools" / "preview_assets.png"), "PNG")
    print("ok")


if __name__ == "__main__":
    main()
