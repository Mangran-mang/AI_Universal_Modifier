"""无需安装即可启动 AI 万能修改器。"""

import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parent
ERROR_LOG = PROJECT_ROOT / "data" / "启动错误.log"


def main() -> int:
    """把源码目录加入模块路径并启动应用，返回退出码。"""
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
    from universal_modifier.__main__ import main as application_main

    return application_main()


def write_error_log(error: BaseException) -> None:
    """把启动异常追加写入本机日志，写入失败时静默跳过。"""
    stack_text = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    try:
        ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
        with ERROR_LOG.open("a", encoding="utf-8") as file:
            stamp = datetime.now().isoformat(timespec="seconds")
            file.write(f"\n===== {stamp} =====\n{stack_text}")
    except OSError:
        return


def run() -> int:
    """启动应用并把未预期的异常落到日志，返回退出码。"""
    try:
        return main()
    except Exception as error:  # noqa: BLE001 - 桌面程序需要在无控制台时也能留下诊断信息
        if sys.stderr is not None:
            traceback.print_exc()
        write_error_log(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
