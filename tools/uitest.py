"""UI 冒烟测试：真起进程、真点卡片、真打勾、真关掉，并把界面渲染成图给我自己看。

跑法： QT_QPA_PLATFORM=offscreen .venv\\Scripts\\python.exe tools\\uitest.py
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 同 selftest：测试数据一律放临时目录，不许碰用户真实的 data（import 之前设好）
SCRATCH_DATA = Path(r"C:\gcc_temp\naiwa_uitest_data")
os.environ["NAIWA_DATA"] = str(SCRATCH_DATA)

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from naiwa.app import NaiwaApp  # noqa: E402
from naiwa.config import KIND_FOLDER, KIND_URL, MATCH_PATH, Item  # noqa: E402

OUT = ROOT / "tools"
PROBE = Path(r"C:\gcc_temp\naiwa_probe")
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail else ""))


def pump(app: QApplication, ms: int) -> None:
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()


def render(widget, path: Path, backdrop: str | None = None) -> None:
    img = widget.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    if backdrop:
        out = QImage(img.size(), QImage.Format.Format_ARGB32)
        out.fill(QColor(backdrop))
        p = QPainter(out)
        p.drawImage(0, 0, img)
        p.end()
        img = out
    img.save(str(path), "PNG")
    print(f"  已渲染 {path.name} {img.width()}x{img.height()}")


def main() -> int:
    shutil.rmtree(SCRATCH_DATA, ignore_errors=True)
    real_cfg = ROOT / "data" / "config.json"
    cfg_before = real_cfg.stat().st_mtime_ns if real_cfg.exists() else None
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    naiwa = NaiwaApp(app)
    store = naiwa.store

    live = PROBE / "naiwa_probe.exe"
    dead = PROBE / "naiwa_dead.exe"
    if not live.exists():
        # 探针平时由 selftest 造，而本脚本末尾又把它删了，害得两个必须按顺序跑。自己造一份。
        print("探针不在，自己造一份")
        import selftest as logic   # noqa: F401  它顶上那句 NAIWA_DATA 影响不到这里：paths 早就 import 好了

        logic.make_probe()
    if not live.exists():
        print(f"探针造不出来：{live}")
        return 1

    store.items = [
        Item.new("星露谷物语", str(live), kind="exe", args=str(PROBE / "sleepy.py"),
                 exe_path=str(live), match_by=MATCH_PATH),
        Item.new("会秒退的程序", str(dead), kind="exe", args=str(PROBE / "poof.py"),
                 exe_path=str(dead), match_by=MATCH_PATH),
        Item.new("课件文件夹", r"C:\gcc_temp", kind=KIND_FOLDER),
        Item.new("学校官网", "https://www.ecnu.edu.cn", kind=KIND_URL),
    ]
    store.save()
    naiwa.panel.rebuild(store.items)
    naiwa.show_panel(True)
    pump(app, 400)

    print("\n[1] 面板渲染")
    render(naiwa.panel, OUT / "shot_panel_empty.png")
    check("面板显示出来了", naiwa.panel.isVisible())
    check("四个条目都在", len(naiwa.panel.cards) == 4, str(len(naiwa.panel.cards)))

    from naiwa.panel import COLS as GRID_COLS, PANEL_W

    shown = [c.frameGeometry() for c in naiwa.panel.cards.values() if c.isVisible()]
    top = min(g.top() for g in shown)
    row1 = [g for g in shown if g.top() == top]
    check(f"面板宽 {PANEL_W}（原来 336 的两倍）", naiwa.panel.width() == PANEL_W,
          str(naiwa.panel.width()))
    check(f"一横排放满 {GRID_COLS} 张卡片", len(row1) == GRID_COLS, f"{len(row1)} 张")
    check("三张是并排，不是各占一行", len({g.left() for g in row1}) == GRID_COLS,
          str(sorted(g.left() for g in row1)))
    check("卡片没有越出面板右边缘",
          all(g.right() <= naiwa.panel.width() - 26 for g in shown),
          f"最右到 {max(g.right() for g in shown)}，面板宽 {naiwa.panel.width()}")

    print("\n[2] 点第一张卡片 = 真的启动程序")
    first = store.items[0]
    naiwa.toggle_item(first.id)
    pump(app, 2500)
    st = naiwa.tracker.status.get(first.id)
    check("状态变运行中", bool(st and st.running), st.label if st else "无状态")
    card = naiwa.panel.cards[first.id]
    check("卡片副标题写了运行中", "运行中" in card.state.text(), card.state.text())
    check("勾上了", st is not None and st.running)
    render(naiwa.panel, OUT / "shot_panel_running.png")
    render(naiwa.pet, OUT / "shot_pet.png", "#DCE6F2")

    print("\n[3] 模拟用户自己手动打开第二个程序（绕过我们）")
    import subprocess

    outside = subprocess.Popen([str(live), str(PROBE / "sleepy.py")], close_fds=True)
    pump(app, 3000)
    st2 = naiwa.tracker.status.get(first.id)
    check("检测到多个进程", bool(st2 and len(st2.pids) >= 2), f"pids={st2.pids if st2 else []}")

    print("\n[4] 奶蛙说话 + 挥手帧")
    naiwa.pet.say("星露谷物语 开着呢，给你勾上了")
    naiwa.pet.wave(6)
    pump(app, 200)
    render(naiwa.pet, OUT / "shot_pet_bubble.png", "#DCE6F2")
    check("气泡有文字", bool(naiwa.pet._bubble))
    check("用的是挥手图", naiwa.pet._current() is naiwa.pet._wave)

    print("\n[5] 全部关掉")
    naiwa.close_all()
    pump(app, 5000)
    st3 = naiwa.tracker.status.get(first.id)
    check("真的都关掉了", bool(st3 and not st3.running), st3.label if st3 else "无状态")
    if outside.poll() is None:
        outside.kill()
    render(naiwa.panel, OUT / "shot_panel_closed.png")

    print("\n[6] 添加对话框能打开能算检测方式")
    from naiwa.dialogs import ItemDialog

    dlg = ItemDialog(None, naiwa.panel)
    dlg.ed_target.setText(str(live))
    check("对话框解析出 exe", "naiwa_probe" in dlg.lbl_detect.text().lower()
          or "naiwa_probe" in dlg.lbl_detect.text(), dlg.lbl_detect.text()[:60])
    item = dlg.build_item(str(live), "exe")
    check("生成的条目带 exe_path", item.exe_path.endswith("naiwa_probe.exe"), item.exe_path)
    dlg.deleteLater()

    print("\n[7] 卡片右键菜单需要的信号都接上了")
    for sig in ("toggled", "editRequested", "removeRequested", "moveRequested", "revealRequested"):
        check(f"Panel.{sig}", hasattr(naiwa.panel, sig))

    print("\n[8] 开机自启读得到状态（不写注册表）")
    from naiwa import autostart

    check("autostart 能读", autostart.is_enabled() in (True, False), autostart.command_line())

    print("\n[9] 透明的地方不能吃点击（不然桌宠会挡住桌面）")
    pet = naiwa.pet
    body = pet._sprite_rect().center()
    body_pt = QPoint(int(body.x()), int(body.y()))
    gap = QPoint(pet.width() // 2, pet.height() - 22)   # 两腿之间是空的
    check("奶蛙肚子上点得中", pet._hit(body_pt))
    check("左上角透明处不拦点击", not pet._hit(QPoint(3, 3)))
    check("左边空白处不拦点击", not pet._hit(QPoint(3, pet.height() // 2)))
    check("两腿之间的空隙不拦点击", not pet._hit(gap))
    check("脚底下方不拦点击", not pet._hit(QPoint(pet.width() // 2, pet.height() - 2)))

    print("\n[11] 拖完奶蛙，位置必须当场存下来（这一条以前是静默失败的）")
    from PySide6.QtCore import Qt as Qtc
    from PySide6.QtTest import QTest

    from naiwa.config import Store as StoreCls

    pet.move(300, 300)
    pump(app, 80)
    center = QPoint(int(pet._sprite_rect().center().x()), int(pet._sprite_rect().center().y()))
    QTest.mousePress(pet, Qtc.MouseButton.LeftButton, Qtc.KeyboardModifier.NoModifier, center)
    pump(app, 60)
    QTest.mouseMove(pet, QPoint(center.x() + 60, center.y() + 40))
    pump(app, 60)
    QTest.mouseMove(pet, QPoint(center.x() + 160, center.y() + 90))
    pump(app, 60)
    QTest.mouseRelease(pet, Qtc.MouseButton.LeftButton, Qtc.KeyboardModifier.NoModifier,
                       QPoint(center.x() + 160, center.y() + 90))
    pump(app, 250)
    moved = (pet.x(), pet.y())
    check("拖拽真的把奶蛙挪走了", moved != (300, 300), str(moved))
    check("state.json 当场被写出来", (SCRATCH_DATA / "state.json").exists())
    again = StoreCls()
    check("重新读回来的位置就是拖完的位置", again.pet_pos == moved, f"{again.pet_pos} vs {moved}")
    check("异常没有偷偷发生（app.log 不该出现）", not (SCRATCH_DATA / "app.log").exists())

    print("\n[12] 存过位置之后再启动不能崩（screenAt 收到元组那次就是崩在这）")
    for spot in [(0, 0), (600, 400), (99999, 99999)]:
        store.pet_pos = spot
        try:
            naiwa._restore_geometry()
            check(f"记录的位置是 {spot} 时奶蛙照样站得住", True)
        except Exception as exc:  # noqa: BLE001
            check(f"记录的位置是 {spot} 时奶蛙照样站得住", False, f"{type(exc).__name__}: {exc}")
    avail = app.primaryScreen().availableGeometry()
    got = naiwa.pet.frameGeometry()
    check("位置落在不存在的屏幕上会被拉回可见范围",
          avail.contains(got.center()), f"落点 {got.getRect()} 中心在 {avail.getRect()} 内：{avail.contains(got.center())}")
    check("存着的原始记录不被改写（只有重新拖才改）", store.pet_pos == (99999, 99999),
          str(store.pet_pos))

    print("\n[12b] 点卡片 = 收到后台 / 调出来，绝不关程序；关程序只走左边那个方框")
    from naiwa import proclaunch as pl

    def wait_running(item_id: str, want: bool, timeout_ms: int = 12000) -> bool:
        end = time.time() + timeout_ms / 1000
        while time.time() < end:
            st = naiwa.tracker.status.get(item_id)
            if bool(st and st.running) == want:
                return True
            pump(app, 200)
        return False

    boxed = store.items[0]
    naiwa.check_item(boxed.id)                     # 点方框：开
    up = wait_running(boxed.id, True)
    check("点方框 → 程序起来了", up, boxed.name)
    st_box = naiwa.tracker.status.get(boxed.id)
    pids_box = list(st_box.pids) if st_box else []
    state = pl.window_state(pids_box) if pids_box else "none"
    check("探针本来就没窗口，收也收不起来", state == "none", state)
    naiwa.toggle_item(boxed.id)                    # 点卡片：想收到后台（这里收不起来）
    pump(app, 2500)
    st_after = naiwa.tracker.status.get(boxed.id)
    check("没有窗口时点卡片，程序还在 —— 卡片永不关程序",
          bool(st_after and st_after.running), st_after.label if st_after else "无状态")
    card_box = naiwa.panel.cards[boxed.id]
    check("卡片把两种点击分开成两个信号",
          hasattr(card_box, "checkClicked") and hasattr(card_box, "toggled"))
    naiwa.check_item(boxed.id)                     # 点方框：关
    down = wait_running(boxed.id, False)
    check("再点方框 → 真的关掉了", down,
          (naiwa.tracker.status.get(boxed.id).label if naiwa.tracker.status.get(boxed.id) else ""))

    # 真的造两个鼠标事件按下去，看它们各自走到哪条路
    from PySide6.QtCore import QEvent, QPointF, Qt as Qc
    from PySide6.QtGui import QMouseEvent

    seen: list[tuple[str, str]] = []
    card_box.checkClicked.connect(lambda i: seen.append(("方框", i)))
    card_box.toggled.connect(lambda i: seen.append(("卡片", i)))

    def fake_click(x: float, y: float) -> None:
        pos = QPointF(x, y)
        glob = QPointF(card_box.mapToGlobal(QPoint(int(x), int(y))))
        for kind, buttons in ((QEvent.Type.MouseButtonPress, Qc.MouseButton.LeftButton),
                              (QEvent.Type.MouseButtonRelease, Qc.MouseButton.NoButton)):
            ev = QMouseEvent(kind, pos, glob, Qc.MouseButton.LeftButton, buttons,
                             Qc.KeyboardModifier.NoModifier)
            if kind == QEvent.Type.MouseButtonPress:
                card_box.mousePressEvent(ev)
            else:
                card_box.mouseReleaseEvent(ev)

    fake_click(22, card_box.height() / 2)                 # 左边方框中心
    fake_click(card_box.width() * 0.62, card_box.height() / 2)   # 卡片中间偏右
    check("点左边方框 → 走「开/关」那条路", bool(seen) and seen[0][0] == "方框", str(seen))
    check("点卡片其它地方 → 走「收放后台」那条路",
          len(seen) > 1 and seen[1][0] == "卡片", str(seen))

    print("\n[13] 名字超长不撑破卡片；筛选后不留空洞")
    long_name = "一个名字特别特别长的程序快捷方式"
    store.items[0].name = long_name
    naiwa.panel.rebuild(store.items)
    pump(app, 150)
    lc = naiwa.panel.cards[store.items[0].id]
    txt = lc.name.text()
    check("长名字打省略号而不是把卡片撑破", txt != long_name and txt.endswith("…"), txt)
    check("卡片宽度没被长名字顶大", lc.width() < 230, str(lc.width()))
    first_tl = min((c.frameGeometry().topLeft() for c in naiwa.panel.cards.values()
                    if c.isVisible()), key=lambda p: (p.y(), p.x()))
    naiwa.panel.search.setText("课件")
    pump(app, 120)
    vis = [c for c in naiwa.panel.cards.values() if c.isVisible()]
    check("筛到只剩一张时它顶回第一个格子（中间不留空位）",
          len(vis) == 1 and vis[0].frameGeometry().topLeft() == first_tl,
          f"{len(vis)} 张，位置 {vis[0].frameGeometry().getRect() if vis else '无'}，应在 {first_tl}")
    naiwa.panel.search.clear()
    pump(app, 120)
    check("清空筛选又都回来了", len([c for c in naiwa.panel.cards.values() if c.isVisible()]) == 4)

    # 收拾干净
    store.items = []
    store.save()
    naiwa.tracker.stop()
    shutil.rmtree(PROBE, ignore_errors=True)

    print("\n[14] 测试有没有污染用户真实的配置")
    cfg_after = real_cfg.stat().st_mtime_ns if real_cfg.exists() else None
    check("data\\config.json 一个字节都没被改", cfg_before == cfg_after,
          f"{cfg_before} -> {cfg_after}")
    check("测试数据确实写在临时目录", (SCRATCH_DATA / "config.json").exists(), str(SCRATCH_DATA))

    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n结果：{len(RESULTS) - len(failed)}/{len(RESULTS)} 通过")
    if failed:
        print("失败项：" + "、".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
