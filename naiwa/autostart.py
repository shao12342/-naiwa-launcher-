"""开机自启：写 HKCU\\...\\CurrentVersion\\Run，登录时由系统拉起。

用 pythonw.exe 启动 run.py，所以开机后不会闪一个黑窗口出来。
"""

from __future__ import annotations

import sys

from .paths import entry_script, pythonw

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "NaiwaLauncher"


def command_line() -> str:
    entry = entry_script()
    if entry.lower().endswith(".exe"):
        return f'"{entry}"'
    return f'"{pythonw()}" "{entry}"'


def read_value() -> str:
    """注册表里现在记的那条命令（没有就空串）。"""
    if sys.platform != "win32":
        return ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
    except OSError:
        return ""
    return str(value)


def is_enabled() -> bool:
    if sys.platform != "win32":
        return False
    value = read_value()
    if not value:
        return False
    # 认三种痕迹：当前命令、naiwa 字样、奶蛙字样（老版本写的 pythonw 也算）
    return value == command_line() or "naiwa" in value.lower() or "奶蛙" in value


def sync() -> tuple[bool, str]:
    """自启开着但记的还是旧路径（exe 搬家了、改名了、从脚本换成 exe）—— 改写过来。

    没开自启就什么都不做。返回 (是否需要改动/结果, 人话)。
    """
    if not is_enabled():
        return False, "没开自启，不用管"
    if read_value() == command_line():
        return False, "自启指向的就是现在这个程序"
    return set_enabled(True)


def set_enabled(enable: bool) -> tuple[bool, str]:
    """返回 (成功, 人话)。"""
    if sys.platform != "win32":
        return False, "只能在 Windows 上设置开机自启"

    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command_line())
                return True, "开机自启已打开"
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
            return True, "开机自启已关闭"
    except OSError as exc:
        return False, f"注册表写入失败：{exc.strerror or exc}"
