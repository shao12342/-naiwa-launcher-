"""打包好的 exe 的实机验收：真的启动它、真的往奶蛙身上点一下、看面板开没开、看自启有没有跟着搬家。

用法： .venv\\Scripts\\python.exe tools\\verify_exe.py
会真的开关桌面上的奶蛙，别在它干活的时候跑。
"""

from __future__ import annotations

import subprocess
import sys
import time

from winprobe import (EXE_NAME, ROOT, WS_EX_TOPMOST, belly_of, check, click,
                      close_all_naiwa, close_window, naiwa_pids, report, wait_pet_window,
                      windows_of)

EXE = ROOT / EXE_NAME


def panel_windows(pids: set[int], pet_hwnd: int) -> list[dict]:
    """除了奶蛙本身以外、够大的那些窗口 —— 面板就长这样。"""
    return [w for w in windows_of(pids)
            if w["hwnd"] != pet_hwnd and (w["rect"][2] - w["rect"][0]) > 300]


def main() -> int:
    if not EXE.exists():
        print("还没有 exe，先跑 tools\\build_exe.py")
        return 1
    print(f"exe: {EXE}\n     {EXE.stat().st_size / 1024 / 1024:.1f} MB")

    print("\n[1] 清掉旧实例（脚本版和 exe 版都算）")
    close_all_naiwa()
    check("桌上没有残留的奶蛙进程", not naiwa_pids(), str(naiwa_pids()))

    print("\n[2] 双击式启动 exe")
    started = time.strftime("%H:%M:%S")
    known: set[int] = set()
    subprocess.Popen([str(EXE)], cwd=str(ROOT))
    pet, pids, spent = wait_pet_window(known=known, timeout=30)
    check("exe 起来了，奶蛙有窗口", bool(pet), f"进程共 {len(pids)} 个，等了 {spent:.0f}s")
    if not pet:
        return report("结果")
    left, top, right, bottom = pet["rect"]
    print(f"    hwnd={pet['hwnd']:#x} 标题={pet['title']!r} 位置=({left},{top})-({right},{bottom})")
    check("窗口置顶", bool(pet["ex"] & WS_EX_TOPMOST), f"exstyle={pet['ex']:#010x}")
    check("窗口尺寸正常", 300 <= (right - left) <= 430 and 360 <= (bottom - top) <= 470,
          f"{right - left}x{bottom - top} 物理像素")

    print("\n[3] 真往肚子上点一下，面板应该弹出")
    cx, cy = belly_of(pet["rect"])
    click(pet["hwnd"], cx - left, cy - top)
    time.sleep(1.5)
    panel = panel_windows(set(pids), pet["hwnd"])
    check("面板出现了", bool(panel), str([(w["title"], w["rect"]) for w in panel]))
    if panel:
        check("面板也置顶", bool(panel[0]["ex"] & WS_EX_TOPMOST), f"exstyle={panel[0]['ex']:#010x}")

    print("\n[4] 截图留证（面板开着的时候）")
    subprocess.run([sys.executable, str(ROOT / "tools" / "screenshot_pet.py")],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("截图已存 tools/desktop_crop.png", (ROOT / "tools" / "desktop_crop.png").exists())

    print("\n[5] 再点一下，面板收起")
    click(pet["hwnd"], cx - left, cy - top)
    time.sleep(1.2)
    check("面板收起了", not panel_windows(set(pids), pet["hwnd"]))

    print("\n[6] 开机自启：开着的话搬家后指向本 exe；关着的话不偷偷开")
    from naiwa import autostart
    import json

    was = autostart.is_enabled()
    stored = autostart.read_value()
    print(f"    注册表: {stored or '（空）'}")
    if was:
        check("搬家之后自启仍指向这个 exe",
              EXE.name.lower() in stored.lower() and str(ROOT).lower() in stored.lower(), stored)
        check("is_enabled 认得当前指针", autostart.is_enabled())
    else:
        # 用户没开自启：启动时不许偷偷写注册表，配置也要和注册表一致
        check("自启关着时启动不偷偷写注册表", not stored, stored)
        cfg = json.loads((ROOT / "data" / "config.json").read_text(encoding="utf-8"))
        check("配置里的自启和注册表一致", cfg.get("settings", {}).get("autostart") is False,
              str(cfg.get("settings", {}).get("autostart")))
    # 搬家修复逻辑单独验：把注册表读换成"老路径"，看 sync() 会不会改写。
    # 只打桩不真写，不在用户机器上留痕迹。
    orig_read, orig_set = autostart.read_value, autostart.set_enabled
    calls: list[bool] = []
    autostart.read_value = lambda: r"C:\old\place\naiwa_launcher\奶蛙启动台.exe"
    autostart.set_enabled = lambda on: (calls.append(on), (True, "ok"))[1]
    try:
        changed, _message = autostart.sync()
    finally:
        autostart.read_value, autostart.set_enabled = orig_read, orig_set
    check("搬家后 sync() 会改写旧指针", changed is True and calls == [True],
          f"changed={changed} calls={calls}")

    print("\n[7] 命令行开关（windowed exe 没控制台，会弹窗回答，这里替它点掉）")
    before = set(pids)
    proc = subprocess.Popen([str(EXE), "--autostart", "status"])
    dialogs: list[dict] = []
    deadline = time.time() + 25   # onefile 每次启动都要先解压，而且弹窗在子进程里
    while time.time() < deadline:
        time.sleep(0.5)
        fresh = set(naiwa_pids(only_exe=True)) - before
        if fresh:
            dialogs = windows_of(fresh)
            if dialogs:
                break
    for w in dialogs:
        close_window(w["hwnd"])
    check("弹窗出现了", bool(dialogs), str([w["title"] for w in dialogs]))
    try:
        rc = proc.wait(timeout=25)
    except subprocess.TimeoutExpired:
        proc.kill()
        rc = -1
    check("--autostart status 正常退出", rc == 0, f"rc={rc}")

    print("\n[8] 硬杀（模拟关机强杀）再起来，条目和站位不能丢")
    from naiwa.config import Store
    from naiwa.proclaunch import _terminate

    before_items = [i.name for i in Store().items]
    before_pos = pet["rect"]
    for pid in naiwa_pids():
        _terminate(pid)                       # 不给它任何收尾机会，跟关机一样
    time.sleep(1.0)
    check("硬杀之后配置里条目还在", [i.name for i in Store().items] == before_items,
          str(before_items))
    known = set(naiwa_pids())
    subprocess.Popen([str(EXE)], cwd=str(ROOT))
    again, _, _ = wait_pet_window(known=known, timeout=30)
    check("重启后奶蛙站回原来的位置", bool(again) and again["rect"] == before_pos,
          f"{before_pos} -> {again and again['rect']}")
    check("重启后条目一条不少", [i.name for i in Store().items] == before_items,
          str([i.name for i in Store().items]))

    code = report(f"结果（启动时刻 {started}）")
    if code == 0:
        print("奶蛙现在正站在桌面上，跑的是打包好的 exe。")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
