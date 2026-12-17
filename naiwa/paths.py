"""运行期路径约定。"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def app_root() -> Path:
    """程序根目录（run.py 所在处；打包成 exe 时是 exe 所在处）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT = app_root()

_real_cache: dict[str, str] = {}


def canonical_key(path: str) -> str:
    """把路径变成「用来比是不是同一个文件」的形式：解联接、统一大小写和分隔符。

    为什么必须解联接：像电脑管家的「迁移文件」会把微信、QQ 的真身挪到 D 盘，
    原位置留一个 Junction。快捷方式、注册表里记的还是 C 盘那条，而系统报告的进程
    路径是解完联接的 D 盘真身 —— 不解开就永远比不中，明明开着却说没开。
    """
    raw = str(path or "").strip().strip('"')
    if not raw:
        return ""
    hit = _real_cache.get(raw)
    if hit is not None:
        return hit
    try:
        real = os.path.realpath(raw)          # 解 junction / 符号链接 / 8.3 短名
    except OSError:
        real = raw
    key = os.path.normcase(os.path.normpath(real))
    if len(_real_cache) > 4000:
        _real_cache.clear()
    _real_cache[raw] = key
    return key


def assets_dir() -> Path:
    """素材出处。

    打包成 exe（PyInstaller onefile）时素材是打在 exe 里的，运行时解压到一个临时目录，
    `sys._MEIPASS` 就是它 —— 这样 exe 旁边不需要再放 assets 文件夹。
    没打包时就是项目里的 assets\\。
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "assets"
        if bundled.is_dir():
            return bundled
    return APP_ROOT / "assets"


ASSETS = assets_dir()
# 配置、日志永远写在 exe（或项目根）旁边，不能写进随开随丢的临时目录
DATA = Path(os.environ.get("NAIWA_DATA") or (APP_ROOT / "data"))
CONFIG_FILE = DATA / "config.json"
LOG_FILE = DATA / "app.log"
ASSET_STATE = DATA / "state.json"


def ensure_dirs() -> None:
    DATA.mkdir(parents=True, exist_ok=True)


def pythonw() -> str:
    """无控制台的 Python 解释器，用于开机自启。"""
    if getattr(sys, "frozen", False):
        return sys.executable
    exe = Path(sys.executable)
    cand = exe.with_name("pythonw.exe")
    if cand.exists():
        return str(cand)
    return str(exe)


def entry_script() -> str:
    if getattr(sys, "frozen", False):
        return sys.executable
    return str(APP_ROOT / "run.py")
