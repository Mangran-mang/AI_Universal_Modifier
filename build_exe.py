"""把工具打包成 Windows 可执行文件，数据保存在 exe 同目录的 data 文件夹。

用法::

    python build_exe.py

产物在 ``dist/AI万能修改器/``，双击其中的 ``AI万能修改器.exe`` 即可启动。
采用目录模式（onedir）而不是单文件：启动更快，data 文件夹就在旁边，
杀毒软件对单文件自解压包的误报也更严重。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "AI万能修改器"
SOURCE = ROOT / "src"
ENTRY = ROOT / "launcher.py"
ICON = ROOT / "assets" / "app.ico"
DIST = ROOT / "dist"
WORK = ROOT / "build"

# 这些库大量使用运行时动态导入，静态分析容易漏，显式收集整包。
COLLECT_PACKAGES = (
    "langchain",
    "langchain_core",
    "langchain_openai",
)
EXCLUDE_MODULES = (
    "tests",
    "unittest",
    "tkinter",
    "pytest",
)


def _pyinstaller_arguments() -> list[str]:
    """组装 PyInstaller 参数，返回参数列表。"""
    arguments = [
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--name",
        NAME,
        "--paths",
        str(SOURCE),
        "--distpath",
        str(DIST),
        "--workpath",
        str(WORK),
        "--specpath",
        str(WORK),
        "--hidden-import",
        "universal_modifier.__main__",
        "--collect-submodules",
        "universal_modifier",
        str(ENTRY),
    ]
    if ICON.is_file():
        # exe 文件本身的图标，同时把 assets 打进去供窗口图标使用
        arguments.extend(["--icon", str(ICON)])
        arguments.extend(
            ["--add-data", f"{ROOT / 'assets'}{os.pathsep}assets"]
        )
    for package in COLLECT_PACKAGES:
        arguments.extend(["--collect-all", package])
    for module in EXCLUDE_MODULES:
        arguments.extend(["--exclude-module", module])
    return arguments


def _run_pyinstaller(arguments: list[str]) -> int:
    """在当前进程内运行 PyInstaller，返回退出码。

    不走子进程：子进程方式在部分带注入钩子的环境里会异常退出，
    而 PyInstaller 本身支持直接调用。
    """
    from PyInstaller.__main__ import run as pyinstaller_run

    try:
        pyinstaller_run(arguments)
    except SystemExit as error:
        return int(error.code or 0)
    return 0


def _prepare_data_directory(target: Path) -> None:
    """在产物旁边准备空的 data 目录，方便用户看到数据放哪。"""
    data = target / "data"
    data.mkdir(parents=True, exist_ok=True)
    readme = data / "说明.txt"
    if not readme.exists():
        readme.write_text(
            "这个文件夹保存本工具的全部数据：\n"
            "  设置.json        模型与界面设置\n"
            "  会话记录.json     游戏与会话列表\n"
            "  修改器\\           生成的修改器\n"
            "  扫描会话\\         未完成的扫描进度\n"
            "  备份\\             每次改文件前的原始副本\n"
            "  日志\\             工具调用、写入审计、运行日志\n"
            "\n"
            "换电脑时把整个文件夹一起复制即可迁移。\n",
            encoding="utf-8",
        )


def main() -> int:
    """执行打包并在产物旁建立数据目录，返回退出码。"""
    if sys.platform != "win32":
        print("当前打包脚本只针对 Windows。")
        return 1
    if not ENTRY.is_file():
        print(f"找不到入口文件：{ENTRY}")
        return 1
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("还没有安装打包工具，请先执行：")
        print("  .venv\\Scripts\\python.exe -m pip install pyinstaller")
        return 1

    print("开始打包，这一步通常需要几分钟……")
    exit_code = _run_pyinstaller(_pyinstaller_arguments())
    if exit_code != 0:
        print("打包失败，请查看上面的 PyInstaller 输出。")
        return exit_code

    target = DIST / NAME
    executable = target / f"{NAME}.exe"
    if not executable.is_file():
        print(f"打包结束但没有找到可执行文件：{executable}")
        return 1
    _prepare_data_directory(target)
    size = sum(item.stat().st_size for item in target.rglob("*") if item.is_file())
    print(f"打包完成：{executable}")
    print(f"产物大小：{size / 1024 / 1024:.0f} MB")
    print(f"数据目录：{target / 'data'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
