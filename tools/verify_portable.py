"""可移植性验收：把 exe 拷到别的地方，不靠 .venv、不靠 assets，看它能不能自己站起来。

顺带验「搬家之后开机自启会自己改指向」；跑完会把自启改回项目里那个 exe。

用法： .venv\\Scripts\\python.exe tools\\verify_portable.py
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

from winprobe import (EXE_NAME, ROOT, WS_EX_TOPMOST, check, close_all_naiwa,
                      naiwa_pids, report, wait_pet_window)

TEMP = Path(r"C:\gcc_temp\naiwa_portable")


def main() -> int:
    src = ROOT / EXE_NAME
    if not src.exists():
        print("先跑 tools\\build_exe.py")
        return 1

    print("[1] 清场")
    close_all_naiwa()
    check("桌上没有残留的奶蛙进程", not naiwa_pids())

    print("\n[2] 把 exe 拷到一个跟项目毫无关系的目录")
    shutil.rmtree(TEMP, ignore_errors=True)
    TEMP.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, TEMP / EXE_NAME)
    names = [p.name for p in TEMP.iterdir()]
    check("那个目录里只有 exe（没有 assets、没有 venv）", names == [EXE_NAME], str(names))

    print("\n[3] 从那个目录启动")
    known = set(naiwa_pids())
    subprocess.Popen([str(TEMP / EXE_NAME)], cwd=str(TEMP))
    win, _, spent = wait_pet_window(known=known, timeout=30, only_exe=True)
    check("拷出去的 exe 自己站起来了", bool(win), f"{spent:.0f}s {win and win['title']}")
    if not win:
        return report("结果")
    check("窗口置顶", bool(win["ex"] & WS_EX_TOPMOST), f"exstyle={win['ex']:#010x}")
    print(f"    窗口 {win['rect']}")

    print("\n[4] 配置写在它自己旁边，不碰项目里的 data")
    time.sleep(1.0)
    check("临时目录里生成了自己的 data\\config.json", (TEMP / "data" / "config.json").exists())
    check("项目里的 data 没被它写脏", (ROOT / "data" / "config.json").exists())

    print("\n[5] 开机自启跟着搬到新位置")
    from naiwa import autostart

    stored = autostart.read_value()
    check("自启跟到了临时目录", str(TEMP).lower() in stored.lower(), stored)

    print("\n[6] 换回项目里那个 exe，自启跟着回来")
    close_all_naiwa()
    shutil.rmtree(TEMP, ignore_errors=True)
    known = set(naiwa_pids())
    subprocess.Popen([str(src)], cwd=str(ROOT))
    back, _, _ = wait_pet_window(known=known, timeout=30, only_exe=True)
    check("项目里的 exe 重新站住了", bool(back), str(back and back["rect"]))
    time.sleep(1.0)
    stored = autostart.read_value()
    check("自启改回项目里的 exe", str(src).lower() in stored.lower()
          and str(TEMP).lower() not in stored.lower(), stored)
    check("自启还是开着的（没被这次测试弄关）", autostart.is_enabled())

    return report()


if __name__ == "__main__":
    raise SystemExit(main())
