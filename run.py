"""奶蛙启动助手 —— 入口。

打包后直接双击「奶蛙启动台.exe」。
没打包时双击「启动奶蛙.bat」，或者命令行 `python run.py`。

命令行开关（不开界面，用完就走）：
    奶蛙启动台.exe --autostart on|off     设置开机自启
    奶蛙启动台.exe --autostart status     看看现在是什么状态
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _say(text: str) -> None:
    """命令行结果要说得出来 —— 打包成 windowed exe 后是没有控制台的。"""
    if sys.stdout is not None:
        print(text)
        return
    from PySide6.QtWidgets import QApplication, QMessageBox

    if QApplication.instance() is None:
        QApplication([])
    box = QMessageBox()
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("奶蛙启动助手")
    box.setText(text)
    box.exec()


def _cli() -> int | None:
    """处理不需要界面的参数；返回 None 表示继续正常启动。"""
    args = [a.lower() for a in sys.argv[1:]]
    if "--help" in args or "-h" in args:
        _say((__doc__ or "").strip())
        return 0
    if "--autostart" not in args:
        return None
    from naiwa import autostart

    idx = args.index("--autostart")
    want = args[idx + 1] if idx + 1 < len(args) else "status"   # args 已经去掉了程序名，下标能直接用
    if want in ("on", "开", "true", "1"):
        ok, message = autostart.set_enabled(True)
    elif want in ("off", "关", "false", "0"):
        ok, message = autostart.set_enabled(False)
    elif want == "status":
        state = "已打开" if autostart.is_enabled() else "没打开"
        _say(f"开机自启：{state}\n命令：{autostart.command_line()}")
        return 0
    else:
        _say(f"不认识的选择：{want}（可用 on / off / status）")
        return 2
    _say(f"{message}\n命令：{autostart.command_line()}")
    return 0 if ok else 1


def main() -> int:
    code = _cli()
    if code is not None:
        return code

    from PySide6.QtWidgets import QApplication

    from naiwa.app import NaiwaApp, acquire_single_instance, install_error_log, log_error
    from naiwa.paths import LOG_FILE

    install_error_log()      # 没控制台，异常只能往 app.log 里捞
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # 关掉面板不算退出，奶蛙还在桌上

    if not acquire_single_instance(app):
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("奶蛙启动助手")
        box.setText("桌面上已经有一个奶蛙了。\n如果找不到它，看看右下角托盘，或者在任务管理器里结束旧的再开。")
        box.exec()
        return 0

    try:
        window = NaiwaApp(app)  # noqa: F841
    except Exception as exc:  # 崩了也要留个记录，别让桌面悄无声息
        log_error(exc)
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("奶蛙启动助手")
        box.setText(f"奶蛙没站住：{type(exc).__name__}: {exc}")
        box.setInformativeText("详细记录在 " + str(LOG_FILE))
        box.exec()
        return 1

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
