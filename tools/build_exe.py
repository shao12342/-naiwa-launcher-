"""打成单文件 exe。

用法： .venv\\Scripts\\python.exe tools\\build_exe.py
产物： 项目根目录下的「奶蛙启动台.exe」（素材打在 exe 里，旁边不用放 assets）
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
ASCII_NAME = "naiwa"            # 构建时用 ASCII 名，少踩编码坑，最后再改名
FINAL_NAME = "奶蛙启动台"

EXCLUDES = [
    "PySide6.QtNetwork", "PySide6.QtTest", "PySide6.QtSql",
    "PySide6.QtXml", "PySide6.QtConcurrent",
]


def main() -> int:
    if not (ROOT / "assets" / "app.ico").exists():
        print("缺少 assets/app.ico，先跑 tools\\make_assets.py")
        return 1

    shutil.rmtree(BUILD, ignore_errors=True)
    shutil.rmtree(DIST, ignore_errors=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--windowed",                       # 不带控制台黑窗
        "--onefile",                        # 单文件
        "--name", ASCII_NAME,
        "--icon", str(ROOT / "assets" / "app.ico"),
        "--version-file", str(ROOT / "tools" / "version_info.txt"),
        "--add-data", f"{ROOT / 'assets'}{os.pathsep}assets",
        "--distpath", str(DIST),
        "--workpath", str(BUILD),
        "--specpath", str(BUILD),
    ]
    for mod in EXCLUDES:
        cmd += ["--exclude-module", mod]
    cmd.append(str(ROOT / "run.py"))

    print("开始打包（第一次可能要一两分钟）…")
    started = time.time()
    proc = subprocess.run(cmd, cwd=str(ROOT))
    if proc.returncode != 0:
        print(f"PyInstaller 退出码 {proc.returncode}")
        return proc.returncode

    built = DIST / f"{ASCII_NAME}.exe"
    if not built.exists():
        print("打包说成功了，但没找到产物：", built)
        return 1

    final = ROOT / f"{FINAL_NAME}.exe"
    if final.exists():
        try:
            final.unlink()
        except PermissionError:
            print("旧的奶蛙启动台.exe 正在运行，先退出它再打包。")
            return 1
    shutil.copy2(built, final)

    size = final.stat().st_size / 1024 / 1024
    print(f"\n好了：{final}  {size:.1f} MB  用时 {time.time() - started:.0f} 秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
