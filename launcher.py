"""无需安装即可启动 AI 万能修改器。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True


def main() -> int:
    """把源码目录加入模块路径并启动应用，返回退出码。"""
    source_directory = Path(__file__).resolve().parent / "src"
    sys.path.insert(0, str(source_directory))
    from universal_modifier.__main__ import main as application_main

    return application_main()


if __name__ == "__main__":
    raise SystemExit(main())
