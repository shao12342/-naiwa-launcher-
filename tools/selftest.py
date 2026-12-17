"""逻辑自检：真的起一个进程、真的扫描检测、真的关掉。

跑法： .venv\\Scripts\\python.exe tools/selftest.py
不会碰用户的桌面程序，只用临时目录里的一份 pythonw 副本。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 数据目录换成临时目录：绝不碰用户真实的 data\config.json
SCRATCH_DATA = Path(r"C:\gcc_temp\naiwa_selftest_data")
os.environ["NAIWA_DATA"] = str(SCRATCH_DATA)

from PySide6.QtCore import QCoreApplication

from naiwa.config import MATCH_NAME, MATCH_NONE, MATCH_PATH, Item
from naiwa.proclaunch import Launcher, ProcessIndex, _terminate, guess_kind
from naiwa.tracker import Status, Tracker
from naiwa.config import Store

PROBE_DIR = Path(r"C:\gcc_temp\naiwa_probe")
RESULTS: list[tuple[str, bool, str]] = []

# 一个会把自己藏起来的窗口程序（微信收进托盘就是这个样子）。
# 必须用真实的 Qt 平台跑，offscreen 建不出原生窗口。
HIDDEN_WIN_SRC = """
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

app = QApplication(sys.argv)
w = QWidget()
w.setWindowTitle("奶蛙探针窗口")
w.resize(420, 300)
w.show()
QTimer.singleShot(2000, w.hide)      # 藏起来，模拟缩进托盘
QTimer.singleShot(60000, app.quit)
app.exec()
"""


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail else ""))


def wait_for(pred, timeout: float = 12.0, step: float = 0.2) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    return False


def make_probe() -> dict[str, Path]:
    """造两个探针：一个能活 120 秒，一个点开就退（模拟秒退的程序）。

    复制 pythonw 到别处必须把 pythonXX.dll 也带上，否则 0xC0000135 直接崩。
    """
    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    base = Path(sys.base_prefix)
    for pattern in ("python*.dll",):
        for dll in base.glob(pattern):
            shutil.copy2(dll, PROBE_DIR / dll.name)

    live = PROBE_DIR / "naiwa_probe.exe"
    shutil.copy2(base / "pythonw.exe", live)
    (PROBE_DIR / "sleepy.py").write_text("import time\ntime.sleep(120)\n", encoding="utf-8")

    dead = PROBE_DIR / "naiwa_dead.exe"
    shutil.copy2(base / "pythonw.exe", dead)
    (PROBE_DIR / "poof.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")

    return {
        "live": live,
        "live_args": str(PROBE_DIR / "sleepy.py"),
        "dead": dead,
        "dead_args": str(PROBE_DIR / "poof.py"),
    }


def main() -> int:
    shutil.rmtree(SCRATCH_DATA, ignore_errors=True)
    real_cfg = ROOT / "data" / "config.json"
    cfg_before = real_cfg.stat().st_mtime_ns if real_cfg.exists() else None
    app = QCoreApplication([])
    probe = make_probe()
    exe, script = probe["live"], probe["live_args"]
    print(f"探针程序: {exe}")

    store = Store()
    launcher = Launcher()
    tracker = Tracker(store, launcher)
    index = tracker.index

    item = Item.new("探针", str(exe), kind=guess_kind(str(exe)), args=str(script),
                    exe_path=str(exe), match_by=MATCH_PATH)
    store.items = [item]

    print("\n[1] 启动 + 自己启动的状态")
    res = launcher.launch(item)
    check("launcher 报告成功", res.ok, res.message)
    check("拿到进程句柄", res.tracked, f"pid={res.pid}")
    ok = wait_for(lambda: (index.refresh(), launcher.is_ours_alive(item.id))[1])
    check("句柄判定为存活", ok)

    print("\n[2] 进程快照按路径匹配")
    ok = wait_for(lambda: (index.refresh(), bool(index.matching(item)))[1])
    matched = index.matching(item)
    check("按完整路径匹配到进程", ok and matched,
          str([(p.pid, p.name) for p in matched]))
    st = tracker._status_of(item, time.monotonic())
    check("状态=运行中且算我们自己开的", st.running and st.ours, st.label)

    print("\n[3] 关掉")
    pids = [p.pid for p in matched]
    msg = launcher.close(item, pids, graceful=True)
    gone = wait_for(lambda: (index.refresh(),
                             not any(p.pid in pids for p in index.procs))[1])
    check("进程已经消失", gone, msg)
    st2 = tracker._status_of(item, time.monotonic())
    check("状态回到没在运行", not st2.running, st2.label)

    print("\n[4] 用户手动打开（不是我们启动的）也要检测到")
    outside = subprocess.Popen([str(exe), str(script)], close_fds=True)
    found = wait_for(lambda: (index.refresh(), bool(index.matching(item)))[1], timeout=20)
    st3 = tracker._status_of(item, time.monotonic())
    check("手动启动也被扫到", found and st3.running, st3.label)
    check("并且不算我们自己开的", found and not st3.ours)
    check("能拿到 pid", bool(st3.pids), f"pids={st3.pids}")

    print("\n[5] 手动打开的那个，点一下也能关掉")
    msg2 = launcher.close(item, tracker.external_pids(item), graceful=True)
    gone2 = wait_for(lambda: outside.poll() is not None, timeout=20)
    check("进程被结束", gone2, msg2)

    print("\n[5b] 检测关掉 / 匹配不到时，句柄里的 pid 是关得掉的最后线索")
    hidden = Item.new("不检测", str(exe), kind=guess_kind(str(exe)), args=str(script),
                      exe_path=str(exe), match_by=MATCH_NONE)
    store.items = [item, hidden]
    res2 = launcher.launch(hidden)
    check("不检测的条目也启动成功", res2.ok, res2.message)
    check("句柄判定为存活", wait_for(lambda: launcher.is_ours_alive(hidden.id)))
    tracker.refresh()
    check("快照确实匹配不到（检测被关了）", tracker.status[hidden.id].pids == [])
    check("但状态仍算运行中（靠句柄）", tracker.status[hidden.id].running)
    pids2 = tracker.pids_for(hidden)
    check("pids_for 兜底到句柄里的 pid", res2.pid in pids2, f"pids={pids2}")
    msg3 = launcher.close(hidden, pids2, graceful=True)
    check("照样关得掉", wait_for(lambda: not launcher.is_ours_alive(hidden.id), timeout=20), msg3)
    store.items = [item]

    print("\n[5c] 进程在跑、窗口却藏进托盘（微信就是这样）：点它要能叫出来，不是杀掉")
    hidden_py = PROBE_DIR / "hiddenwin.py"
    hidden_py.write_text(HIDDEN_WIN_SRC, encoding="utf-8")
    venv_pythonw = Path(sys.executable).with_name("pythonw.exe")
    # 父进程是 offscreen 跑的，探针必须回到真实平台才建得出原生窗口
    probe_env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    hid = subprocess.Popen([str(venv_pythonw), str(hidden_py)], close_fds=True, env=probe_env)
    try:
        from naiwa.proclaunch import _children_of, app_windows, bring_to_front

        def tree() -> list[int]:
            # venv 的 pythonw.exe 是个壳，真正的解释器和窗口都在它子进程里
            return [hid.pid, *_children_of([hid.pid])]

        def mains():
            return [w for w in app_windows(tree()) if w.title.strip()]

        check("探针的窗口先亮出来了", wait_for(lambda: any(w.visible for w in mains()), timeout=30),
              f"pid={hid.pid}")
        check("接着它自己把窗口藏了（模拟缩进托盘）",
              wait_for(lambda: bool(mains()) and not any(w.visible for w in mains()), timeout=30),
              str([(w.title, w.visible, w.area) for w in mains()]))
        # 有窗口摆着时不能抢：否则「点一下 = 关程序」就变成「点一下 = 叫到前面」了
        check("窗口根本看不见时 bring_to_front 返回 True", bring_to_front([hid.pid]))
        check("窗口确实又可见了", wait_for(lambda: any(w.visible for w in mains()), timeout=5))
        check("已经有可见窗口时不再抢（不然关不掉了）", bring_to_front([hid.pid]) is False)

        # 新语义：点卡片 = 收进后台 / 调出来，全程不关程序
        from naiwa.proclaunch import cycle_window, window_state

        check("窗口此刻在屏幕上", window_state(tree()) == "visible", window_state(tree()))
        check("点卡片 → 收进后台（最小化）", cycle_window(tree()) == "backgrounded")
        time.sleep(0.8)
        check("收起来之后算 minimized", window_state(tree()) == "minimized", window_state(tree()))
        check("窗口还在，只是最小化了（不是关掉）", hid.poll() is None)
        check("点卡片 → 又调出来了", cycle_window(tree()) == "restored")
        time.sleep(0.5)
        check("调出来之后算 visible", window_state(tree()) == "visible", window_state(tree()))
        check("收起来再调出来，进程一直没被杀", hid.poll() is None)
    finally:
        _terminate(hid.pid)
    store.items = [item]

    print("\n[6] 匹配模式的行为")
    name_item = Item.new("按名字", str(exe), kind="exe", exe_path=str(exe), match_by=MATCH_NAME)
    check("name 模式用进程名匹配", name_item.exe_name == "naiwa_probe.exe", name_item.exe_name)
    none_item = Item.new("不检测", str(exe), kind="exe", exe_path=str(exe), match_by=MATCH_NONE)
    index.refresh()
    check("none 模式永远不匹配", index.matching(none_item) == [])
    check("folder/url 算 ephemeral",
          Item.new("f", "C:\\", kind="folder").ephemeral
          and Item.new("u", "https://x.com", kind="url").ephemeral)

    print("\n[7] 路径不存在 / 空路径的报错")
    bad = Item.new("坏的", r"C:\不存在\x.exe", kind="exe", exe_path=r"C:\不存在\x.exe")
    r2 = launcher.launch(bad)
    check("不存在的程序给出人话", not r2.ok and "找不到" in r2.message, r2.message)
    r3 = launcher.launch(Item.new("空", "", kind="exe"))
    check("空路径不崩", not r3.ok, r3.message)

    print("\n[8] 秒退的程序不能一直假打勾")
    dead = Item.new("秒退", str(probe["dead"]), kind=guess_kind(str(probe["dead"])),
                    args=probe["dead_args"], exe_path=str(probe["dead"]), match_by=MATCH_PATH)
    store.items = [item, dead]
    r = launcher.launch(dead)
    tracker.mark_starting(dead.id)
    tracker.refresh()
    check("秒退探针启动成功", r.ok, r.message)
    st_now = tracker.status[dead.id]
    check("刚点下时是启动中或运行中", st_now.starting or st_now.running, st_now.label)
    ok = wait_for(lambda: (tracker.refresh(),
                           tracker.status[dead.id].message == "died")[1], timeout=20)
    st4 = tracker.status[dead.id]
    check("进程一退就取消打勾", ok and not st4.running and not st4.starting, st4.label)
    store.items = [item]

    print("\n[9] 配置文件读写往返")
    store.settings.poll_ms = 1234
    store.save()
    again = Store()
    check("配置能读回来", again.settings.poll_ms == 1234, str(again.settings.poll_ms))
    again.settings.poll_ms = 1500
    again.save()

    print("\n[10] 命令行开关的参数解析（打包成 exe 后没有控制台，这是唯一能改自启的入口）")
    import io

    import run as entry

    real_out, real_argv = sys.stdout, list(sys.argv)
    # 只测不改的设置：--autostart on/off 会真写注册表，这里绝不碰
    cases = (
        (["run.py"], None),
        (["run.py", "--help"], 0),
        (["run.py", "--autostart", "status"], 0),
        (["run.py", "--AUTOSTART", "STATUS"], 0),
        (["run.py", "--autostart"], 0),          # 不带值等于 status
        (["run.py", "--autostart", "乱来"], 2),
    )
    for argv, want in cases:
        sys.argv = argv
        sys.stdout = io.StringIO()
        try:
            code = entry._cli()
            said = sys.stdout.getvalue()
        finally:
            sys.stdout = real_out
            sys.argv = real_argv
        label = ("参数 " + (" ".join(argv[1:]) or "（无）") + " -> "
                 + ("继续启动" if want is None else str(want)))
        check(label, code == want, f"实际 {code} · 说了 {len(said)} 字")

    print("\n[11] 目录联接不能骗过检测（电脑管家「迁移文件」把微信挪到 D 盘那种）")
    from naiwa.paths import canonical_key

    real_dir = PROBE_DIR.parent / "naiwa_probe_real"
    link_dir = PROBE_DIR.parent / "naiwa_probe_link"
    shutil.rmtree(real_dir, ignore_errors=True)
    real_dir.mkdir(parents=True)
    for f in list(PROBE_DIR.glob("python*.dll")) + [PROBE_DIR / "naiwa_probe.exe",
                                                    PROBE_DIR / "sleepy.py"]:
        shutil.copy2(f, real_dir / f.name)
    real_exe = real_dir / "naiwa_probe.exe"
    if link_dir.is_symlink() or link_dir.exists():
        os.rmdir(link_dir)                      # 只拆联接，不碰真身
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_dir), str(real_dir)]).returncode == 0
    check("建好了目录联接", made, "没建成就跳过这节")
    if made:
        link_exe = link_dir / "naiwa_probe.exe"
        check("联接路径解得开", canonical_key(str(link_exe)) == canonical_key(str(real_exe)),
              canonical_key(str(link_exe)))
        # 像微信那样：从真身起来的（系统报的路径是 D 盘真身），配置里记的却是联接那条
        runner = Item.new("真身起的", str(real_exe), kind="exe", args=str(real_dir / "sleepy.py"),
                          exe_path=str(real_exe), match_by=MATCH_PATH)
        via_link = Item.new("记的是联接路径", str(link_exe), kind="exe",
                            args=str(real_dir / "sleepy.py"),
                            exe_path=str(link_exe), match_by=MATCH_PATH)
        store.items = [via_link]
        r = launcher.launch(runner)
        check("真身路径的探针起来了", r.ok, r.message)
        ok = wait_for(lambda: (index.refresh(), bool(index.matching(via_link)))[1], timeout=10)
        hits = index.matching(via_link)
        check("配置记的是联接路径，也认得出真身进程", ok and hits,
              str([(h.pid, h.path) for h in hits]))
        other = Item.new("同名但在别处", str(real_exe), kind="exe",
                         exe_path=str(real_dir / "second" / "naiwa_probe.exe"), match_by=MATCH_PATH)
        check("同名、路径又确实不是同一个的，不算开着", not index.matching(other),
              "路径匹配没退化成名字匹配")
        for h in hits:
            _terminate(h.pid)
        time.sleep(0.6)
        os.rmdir(link_dir)
        shutil.rmtree(real_dir, ignore_errors=True)

    print("\n[12] 会卡的活必须在后台线程做，而且结果一定回得来")
    # 2026-12-07 的事故：启动/关闭/叫窗口都跑在 Qt 主线程上，主线程被 Win32
    # 的同步调用卡住，整只蛙「未响应」。更阴的是改成后台之后，第一版用 Qt 信号
    # 回收结果 —— QThreadPool 跑完就把 QRunnable 连同信号对象一起销毁，
    # 排队回来的结果连收件人都没了，界面上什么反应都没有。
    from naiwa.app import _Task, drain_results, run_bg

    got: list = []
    run_bg(lambda x: x * 2, got.append, 21)
    ok = wait_for(lambda: (drain_results(), bool(got))[1], timeout=5)
    check("后台任务的结果回到了 UI 线程", ok and got == [42], str(got))

    boom: list = []
    run_bg(lambda: 1 / 0, boom.append)
    ok = wait_for(lambda: (drain_results(), bool(boom))[1], timeout=5)
    check("后台任务抛异常也要把异常交回来，不能吞掉",
          ok and isinstance(boom[0], ZeroDivisionError), str(boom))

    check("结果回收不靠 Qt 信号（QRunnable 会被 QThreadPool 销毁）",
          not hasattr(_Task(lambda: None, got.append), "signals"))

    from naiwa import proclaunch as pl

    slow = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    class _FakeItem:
        id = "probe"

    start = time.perf_counter()
    closed = pl.Launcher().close(_FakeItem(), [slow.pid], graceful=True)  # 在后台线程里跑
    cost = time.perf_counter() - start
    check("关一个不退的进程，后台最多等 1.2 秒（原来 3 秒）", cost < 2.0, f"{cost:.2f} 秒 / {closed}")

    print("\n[13] 测试有没有污染用户真实的配置")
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
