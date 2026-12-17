"""用真实 Windows 平台渲染界面截图，但**不 show 窗口**，所以不会打扰桌面。

同时确认字体到底解析成了什么（offscreen 下中文变方框是平台字体库的问题还是我们的问题）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QFontDatabase, QFontInfo, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from naiwa.config import KIND_FOLDER, KIND_URL, MATCH_PATH, Item  # noqa: E402
from naiwa.panel import Panel  # noqa: E402
from naiwa.pet import PetWindow  # noqa: E402
from naiwa.theme import ui_font  # noqa: E402

OUT = ROOT / "tools"


def main() -> int:
    app = QApplication(sys.argv)  # 真实 windows 平台
    fams = QFontDatabase.families()
    want = [f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "微软雅黑", "Segoe UI") if f in fams]
    print("平台:", app.platformName())
    print("系统里能找到的中文字体:", want or "一个都没有（那就是真 bug）")
    f = ui_font(10)
    info = QFontInfo(f)
    print(f"ui_font 请求 {f.family()!r} -> 实际用 {info.family()!r}")
    from PySide6.QtGui import QFontMetricsF

    print("‘奶蛙启动台’宽度:", round(QFontMetricsF(f).horizontalAdvance("奶蛙启动台"), 1))

    items = [
        Item.new("Steam", r"C:\Users\Public\Desktop\Steam.lnk", kind="exe",
                 exe_path=r"D:\new\Steam.exe", match_by=MATCH_PATH),
        Item.new("微信", r"C:\Users\Public\Desktop\微信.lnk", kind="exe",
                 exe_path=r"C:\Program Files\Tencent\Weixin\Weixin.exe", match_by=MATCH_PATH),
        Item.new("星露谷物语", r"C:\gcc_temp\x.exe", kind="exe",
                 exe_path=r"C:\gcc_temp\x.exe", match_by=MATCH_PATH),
        Item.new("会秒退的程序", r"C:\gcc_temp\y.exe", kind="exe"),
        Item.new("课件文件夹", r"C:\gcc_temp", kind=KIND_FOLDER),
        Item.new("学校官网", "https://www.ecnu.edu.cn", kind=KIND_URL),
        Item.new("一个名字特别特别长的程序快捷方式", r"C:\gcc_temp\z.exe", kind="exe"),
        Item.new("Blender", r"C:\Program Files\Blender\blender.exe", kind="exe"),
    ]
    from naiwa.tracker import Status

    panel = Panel()
    panel.rebuild(items)
    panel.apply_status({
        items[0].id: Status(running=True, ours=False, pids=[1]),
        items[1].id: Status(running=True, ours=False, pids=[1, 2, 3, 4, 5]),
        items[2].id: Status(running=True, ours=True, pids=[9]),
    }, 3, len(items))
    panel.switch_boot.setChecked(True)
    panel.resize(panel.sizeHint())
    panel.ensurePolished()
    panel.layout().activate()
    pm = panel.grab()
    img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    img.save(str(OUT / "shot_real_panel.png"), "PNG")
    print("已保存 tools/shot_real_panel.png", img.width(), img.height())

    pet = PetWindow(scale=1.0)
    pet.say("星露谷物语 开着呢，给你勾上了")
    pet.wave(30)
    pet.ensurePolished()
    pm2 = pet.grab()
    out = QImage(pm2.size(), QImage.Format.Format_ARGB32)
    out.fill("#DCE6F2")
    p = QPainter(out)
    p.drawImage(0, 0, pm2.toImage())
    p.end()
    out.save(str(OUT / "shot_real_pet.png"), "PNG")
    print("已保存 tools/shot_real_pet.png", out.width(), out.height())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
