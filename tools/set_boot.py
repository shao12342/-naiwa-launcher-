"""打开/关闭开机自启，并读回来确认真的写进注册表了。

用法： python tools\\set_boot.py on|off
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from naiwa import autostart  # noqa: E402

want = (sys.argv[1] if len(sys.argv) > 1 else "on").lower() in ("on", "1", "true", "开")
ok, msg = autostart.set_enabled(want)
print(msg)
print("命令:", autostart.command_line())
print("读回 is_enabled():", autostart.is_enabled())

import winreg  # noqa: E402

try:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY) as key:
        value, kind = winreg.QueryValueEx(key, autostart.VALUE_NAME)
    print(f"注册表 HKCU\\{autostart.RUN_KEY}\\{autostart.VALUE_NAME} = {value}  (REG_{kind})")
except FileNotFoundError:
    print(f"注册表里没有 {autostart.VALUE_NAME}（已关闭）")
