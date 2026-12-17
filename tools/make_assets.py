"""把生成的原画处理成透明 PNG 桌宠素材（一次性构建脚本）。

流程：键出品红背景（从边界泛洪，保护脸腮等内部粉色）-> 腐蚀掉 1~2px 色晕
-> 向透明区外扩 3px 颜色（避免缩放后出现品红描边）-> 按人物高度归一化
-> 合成到统一画布并居中靠下 -> 输出多个尺寸。

用法: .venv\\Scripts\\python.exe tools\\make_assets.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SRC_IDLE = Path(sys.argv[1]) if len(sys.argv) > 1 else None
SRC_WAVE = Path(sys.argv[2]) if len(sys.argv) > 2 else None

CANVAS = 512          # 统一画布边长
FIG_H = 448           # 人物归一化高度
BOTTOM_PAD = 18       # 画布底部留白（放阴影）
KEY_TOL = 96          # 与背景色的 RGB 距离阈值
ERODE = 2             # 腐蚀圈数，去掉品红色晕
BLEED = 4             # 颜色外扩圈数


def load_rgba(path: Path) -> QImage:
    img = QImage(str(path))
    if img.isNull():
        raise SystemExit(f"无法读取图片: {path}")
    return img.convertToFormat(QImage.Format.Format_ARGB32)


def key_background(img: QImage, watermark_rect: QRect | None) -> QImage:
    w, h = img.width(), img.height()
    buf = bytearray(img.constBits())
    stride = img.bytesPerLine()
    px = lambda x, y: (y * stride + x * 4)  # noqa: E731

    if watermark_rect is not None:
        # 水印区域先占位，等背景色估计出来后再填（见下方），免得干扰包围盒
        wm = watermark_rect.getRect()

    # 背景色 = 四条边的中位数
    samples = []
    for x in range(0, w, 7):
        for y in (0, 1, h - 2, h - 1):
            p = px(x, y)
            samples.append((buf[p + 2], buf[p + 1], buf[p + 0]))
    for y in range(0, h, 7):
        for x in (0, 1, w - 2, w - 1):
            p = px(x, y)
            samples.append((buf[p + 2], buf[p + 1], buf[p + 0]))
    samples.sort(key=lambda c: c[0] + c[1] + c[2])
    br, bg_, bb = samples[len(samples) // 2]
    print(f"背景色估计: #{br:02X}{bg_:02X}{bb:02X}")

    if watermark_rect is not None:
        bx, by, bw, bh = wm
        for y in range(max(0, by), min(h, by + bh)):
            for x in range(max(0, bx), min(w, bx + bw)):
                p = px(x, y)
                buf[p + 0] = bb
                buf[p + 1] = bg_
                buf[p + 2] = br
                buf[p + 3] = 0xFF

    tol2 = KEY_TOL * KEY_TOL
    keyed = bytearray(w * h)  # 1 = 与背景足够接近
    for y in range(h):
        row = y * stride
        base = y * w
        for x in range(w):
            p = row + x * 4
            dr = buf[p + 2] - br
            dg = buf[p + 1] - bg_
            db = buf[p + 0] - bb
            if dr * dr + dg * dg + db * db <= tol2:
                keyed[base + x] = 1

    # 从四条边泛洪，只有与边界连通的背景才抹掉（保护脸腮、奶瓶里的深色等内部区域）
    bgmask = bytearray(w * h)
    stack = []
    for x in range(w):
        for y in (0, h - 1):
            i = y * w + x
            if keyed[i] and not bgmask[i]:
                bgmask[i] = 1
                stack.append(i)
    for y in range(h):
        for x in (0, w - 1):
            i = y * w + x
            if keyed[i] and not bgmask[i]:
                bgmask[i] = 1
                stack.append(i)

    while stack:
        i = stack.pop()
        x = i % w
        y = i // w
        if x > 0:
            j = i - 1
            if keyed[j] and not bgmask[j]:
                bgmask[j] = 1
                stack.append(j)
        if x < w - 1:
            j = i + 1
            if keyed[j] and not bgmask[j]:
                bgmask[j] = 1
                stack.append(j)
        if y > 0:
            j = i - w
            if keyed[j] and not bgmask[j]:
                bgmask[j] = 1
                stack.append(j)
        if y < h - 1:
            j = i + w
            if keyed[j] and not bgmask[j]:
                bgmask[j] = 1
                stack.append(j)

    # 腐蚀，削掉品红描边
    # 闭合小缝隙（例如手与脸之间）里也是纯背景色，连通泛洪进不去，这里用严格阈值补一遍
    strict2 = (KEY_TOL - 40) * (KEY_TOL - 40)
    for y in range(h):
        row = y * stride
        base = y * w
        for x in range(w):
            if bgmask[base + x]:
                continue
            p = row + x * 4
            dr = buf[p + 2] - br
            dg = buf[p + 1] - bg_
            db = buf[p + 0] - bb
            if dr * dr + dg * dg + db * db <= strict2:
                bgmask[base + x] = 1

    obj = bytearray(1 - v for v in bgmask)
    for _ in range(ERODE):
        prev = obj
        obj = bytearray(prev)
        for y in range(1, h - 1):
            base = y * w
            for x in range(1, w - 1):
                i = base + x
                if prev[i] and not (
                    prev[i - 1] and prev[i + 1] and prev[i - w] and prev[i + w]
                ):
                    obj[i] = 0

    # 颜色外扩：透明像素借用邻近不透明像素的颜色，缩放时就不会混进品红
    for _ in range(BLEED):
        prev = bytes(buf)
        for y in range(1, h - 1):
            base = y * w
            for x in range(1, w - 1):
                i = base + x
                if obj[i]:
                    continue
                p = y * stride + x * 4
                for j in (i - 1, i + 1, i - w, i + w):
                    if obj[j]:
                        q = (j // w) * stride + (j % w) * 4
                        buf[p + 0] = prev[q + 0]
                        buf[p + 1] = prev[q + 1]
                        buf[p + 2] = prev[q + 2]
                        break

    for y in range(h):
        base = y * w
        alpha_row = y * stride
        for x in range(w):
            buf[alpha_row + x * 4 + 3] = 0xFF if obj[base + x] else 0x00

    out = QImage(bytes(buf), w, h, stride, QImage.Format.Format_ARGB32)
    return out.copy()


def bbox_of(img: QImage) -> QRect:
    w, h = img.width(), img.height()
    buf = img.constBits()
    stride = img.bytesPerLine()
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        row = y * stride
        for x in range(w):
            if buf[row + x * 4 + 3] > 8:
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    return QRect(minx, miny, maxx - minx + 1, maxy - miny + 1)


def compose(img: QImage, box: QRect) -> QImage:
    canvas = QImage(CANVAS, CANVAS, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)
    src = img.copy(box)
    scale = FIG_H / box.height()
    tw, th = max(1, round(box.width() * scale)), FIG_H
    scaled = src.scaled(tw, th, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
    x = (CANVAS - tw) // 2
    y = CANVAS - BOTTOM_PAD - th
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(QPoint(x, y), scaled)
    painter.end()
    return canvas


def main() -> None:
    app = QGuiApplication([])  # noqa: F841 需要 QGuiApplication 才能用字体/缩放相关 API
    ASSETS.mkdir(parents=True, exist_ok=True)
    jobs = [("pet_idle", SRC_IDLE), ("pet_wave", SRC_WAVE)]
    for name, src in jobs:
        if src is None:
            continue
        img = load_rgba(src)
        print(f"\n[{name}] {src.name} {img.width()}x{img.height()}")
        # 右下角水印区域（主体居中，不会延伸到那里）
        wm = QRect(int(img.width() * 0.76), int(img.height() * 0.90),
                   img.width(), img.height())
        flat = key_background(img, wm)
        box = bbox_of(flat)
        print(f"  包围盒: {box.getRect()}")
        out = compose(flat, box)
        path = ASSETS / f"{name}.png"
        out.save(str(path), "PNG")
        print(f"  已写入 {path}")

    idle = ASSETS / "pet_idle.png"
    if idle.exists():
        flat = QImage(str(idle))
        for size in (64, 128, 256):
            icon = flat.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            base = QImage(size, size, QImage.Format.Format_ARGB32)
            base.fill(Qt.GlobalColor.transparent)
            p = QPainter(base)
            p.drawImage((size - icon.width()) // 2, (size - icon.height()) // 2, icon)
            p.end()
            if size == 256:
                base.save(str(ASSETS / "app.ico"), "ICO")
                base.save(str(ASSETS / "icon.png"), "PNG")
                print(f"图标已写入 assets/app.ico, assets/icon.png")
    print("\n完成")


if __name__ == "__main__":
    main()
