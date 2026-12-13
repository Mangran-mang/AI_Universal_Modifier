"""无需安装即可启动 AI 万能修改器，并记录崩溃现场。"""

import faulthandler
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True


def _program_directory() -> Path:
    """返回程序所在目录：打包后取可执行文件位置，源码运行取脚本位置。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


PROJECT_ROOT = _program_directory()
DATA_DIRECTORY = PROJECT_ROOT / "data"
ERROR_LOG = DATA_DIRECTORY / "启动错误.log"
RUNTIME_LOG = DATA_DIRECTORY / "运行日志.log"

_log_stream = None


def _open_log_stream():
    """打开运行日志流，失败时返回空值。"""
    global _log_stream
    if _log_stream is not None:
        return _log_stream
    try:
        DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
        _log_stream = RUNTIME_LOG.open("a", encoding="utf-8", buffering=1)
    except OSError:
        return None
    return _log_stream


def _write_block(title: str, text: str) -> None:
    """把一段诊断文本追加到运行日志，写入失败时静默跳过。"""
    stream = _open_log_stream()
    if stream is None:
        return
    try:
        stamp = datetime.now().isoformat(timespec="seconds")
        stream.write(f"\n===== {stamp} {title} =====\n{text}\n")
        stream.flush()
    except OSError:
        return


def write_error_log(error: BaseException) -> None:
    """把异常堆栈追加到启动错误日志，写入失败时静默跳过。"""
    stack_text = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    try:
        DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
        with ERROR_LOG.open("a", encoding="utf-8") as file:
            stamp = datetime.now().isoformat(timespec="seconds")
            file.write(f"\n===== {stamp} =====\n{stack_text}")
    except OSError:
        return


def configure_crash_logging() -> None:
    """接管标准流、未捕获异常和致命错误，让无控制台启动也能留下现场。"""
    has_console = sys.stderr is not None
    stream = _open_log_stream()
    if stream is not None:
        # pythonw 下 sys.stdout/sys.stderr 为 None，第三方库一写入就会崩，
        # 必须先替换成文件流。
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        try:
            faulthandler.enable(stream, all_threads=True)
        except (OSError, RuntimeError, ValueError):
            pass

    original_hook = sys.excepthook

    def handle_exception(exc_type, exc_value, exc_traceback) -> None:
        """记录主线程未捕获异常，返回空。"""
        text = "".join(
            traceback.format_exception(exc_type, exc_value, exc_traceback)
        )
        if exc_value is not None:
            write_error_log(exc_value)
        _write_block("主线程未捕获异常", text)
        if has_console and original_hook is not None:
            original_hook(exc_type, exc_value, exc_traceback)

    def handle_thread_exception(args) -> None:
        """记录工作线程未捕获异常，返回空。"""
        name = args.thread.name if args.thread is not None else "未知线程"
        text = "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        _write_block(f"线程异常 {name}", text)

    sys.excepthook = handle_exception
    threading.excepthook = handle_thread_exception


def configure_qt_logging() -> None:
    """把 Qt 自身输出的警告和致命消息写入运行日志，失败时返回空。"""
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except ImportError:
        return

    levels = {
        QtMsgType.QtDebugMsg: "Qt调试",
        QtMsgType.QtInfoMsg: "Qt信息",
        QtMsgType.QtWarningMsg: "Qt警告",
        QtMsgType.QtCriticalMsg: "Qt严重",
        QtMsgType.QtFatalMsg: "Qt致命",
    }

    def handler(message_type, context, message) -> None:
        """记录一条 Qt 消息，完成后返回空。"""
        level = levels.get(message_type, "Qt消息")
        _write_block(level, message)

    qInstallMessageHandler(handler)


def main() -> int:
    """把源码目录加入模块路径并启动应用，返回退出码。

    打包运行时模块已经在包里，不需要也不应该再插入源码目录。
    """
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(PROJECT_ROOT / "src"))
    from universal_modifier.__main__ import main as application_main

    return application_main()


def run() -> int:
    """启动应用并把未预期的异常落到日志，返回退出码。"""
    configure_crash_logging()
    configure_qt_logging()
    _write_block("启动", f"工作目录 {PROJECT_ROOT}")
    try:
        return main()
    except Exception as error:  # noqa: BLE001 - 无控制台启动时需要留下诊断信息
        if sys.stderr is not None:
            traceback.print_exc()
        write_error_log(error)
        return 1


if __name__ == "__main__":
    # PyInstaller 的子进程必须在初始化日志和 Qt 之前进入 multiprocessing。
    from multiprocessing import freeze_support

    freeze_support()
    raise SystemExit(run())
