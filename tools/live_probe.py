"""真机调试辅助工具：对运行中的游戏做扫描、筛选和写入。

这个脚本绕过界面的「会话/校验」流程，直接调用底层内存接口，
用于排查「为什么界面流程定位不到」。它不做跨重启验证，也不写审计。

用法::

    python tools/live_probe.py scan    --value 75
    python tools/live_probe.py refine  --value 60
    python tools/live_probe.py write   --address 0x22BB846E150 --expect 60 --value 9999
    python tools/live_probe.py read    --address 0x22BB846E150

默认状态文件是当前目录下的 `_live_state.json`。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.locator.game_runtime import PsutilGameRuntime
from universal_modifier.infrastructure.game.memory.windows_memory import (
    WindowsProcessMemory,
)

DEFAULT_GAME_DIR = Path(r"E:\steam\steamapps\common\Meme Mayhem")
DEFAULT_STATE = Path("_live_state.json")
TYPES = (
    MemoryValueType.INT32,
    MemoryValueType.FLOAT,
    MemoryValueType.DOUBLE,
    MemoryValueType.INT64,
)


def _value_for(name: str, value: float) -> int | float:
    """整数类型返回 int，其余返回 float。"""
    return int(value) if "int" in name else value


def _runtime(game_dir: Path) -> tuple[GameWorkspace, object]:
    """解析工作区并返回运行状态，游戏未运行时退出。"""
    workspace = GameWorkspace(
        name=game_dir.name,
        executable_path=game_dir / f"{game_dir.name}.exe",
        directory=game_dir,
    )
    status = PsutilGameRuntime().inspect(workspace)
    if not getattr(status, "running", False) or status.process_id is None:
        print("游戏没有运行，或没有找到游戏主程序")
        raise SystemExit(1)
    print(f"进程 {status.process_name} PID={status.process_id} 架构={status.architecture}")
    return workspace, status


def command_scan(args: argparse.Namespace) -> int:
    """全量扫描指定数值并保存候选。"""
    _, status = _runtime(args.game_dir)
    memory = WindowsProcessMemory()
    types: dict[str, list[int]] = {}
    for value_type in TYPES:
        found = memory.scan(
            status.process_id,
            value_type,
            _value_for(value_type.value, args.value),
            max_results=200000,
        )
        types[value_type.value] = [item.address for item in found]
        print(f"{value_type.value:7} 候选 {len(found):>7}")
    args.state.write_text(
        json.dumps(
            {"process_id": status.process_id, "value": args.value, "types": types}
        ),
        encoding="utf-8",
    )
    print("已保存基线:", args.state)
    return 0


def command_refine(args: argparse.Namespace) -> int:
    """用新数值筛选已保存的候选。"""
    state = json.loads(args.state.read_text(encoding="utf-8"))
    _, status = _runtime(args.game_dir)
    if status.process_id != state["process_id"]:
        print("进程已经变化，旧候选作废，需要重新 scan")
        return 1
    memory = WindowsProcessMemory()
    survivors: dict[str, list[int]] = {}
    total = 0
    for name, addresses in state["types"].items():
        alive = memory.refine(
            status.process_id,
            MemoryValueType(name),
            _value_for(name, args.value),
            [int(item) for item in addresses],
        )
        survivors[name] = [item.address for item in alive]
        total += len(alive)
        sample = "、".join(f"0x{item.address:X}" for item in alive[:4])
        print(f"{name:7} {len(addresses):>6} → {len(alive):>3}  {sample}")
    print("合计存活:", total)
    state["value"] = args.value
    state["types"] = survivors
    args.state.write_text(json.dumps(state), encoding="utf-8")
    return 0


def command_write(args: argparse.Namespace) -> int:
    """核对期望值后写入新值，并读回确认。"""
    _, status = _runtime(args.game_dir)
    memory = WindowsProcessMemory()
    current = memory.read(status.process_id, MemoryValueType.INT32, [args.address])[0].value
    print(f"写入前 0x{args.address:X} = {current}")
    if current != args.expect:
        print(f"当前值不是 {args.expect}，地址可能已经变化，已终止")
        return 1
    memory.write(status.process_id, MemoryValueType.INT32, [args.address], args.value)
    after = memory.read(status.process_id, MemoryValueType.INT32, [args.address])[0].value
    print(f"写入后 0x{args.address:X} = {after}")
    return 0


def command_read(args: argparse.Namespace) -> int:
    """读取指定地址的四种解释。"""
    _, status = _runtime(args.game_dir)
    memory = WindowsProcessMemory()
    for value_type in TYPES:
        value = memory.read(status.process_id, value_type, [args.address])[0].value
        print(f"0x{args.address:X} as {value_type.value:7} = {value!r}")
    return 0


def main() -> int:
    """解析命令行并分发子命令。"""
    parser = argparse.ArgumentParser(description="真机内存调试辅助工具")
    parser.add_argument(
        "--game-dir",
        type=Path,
        default=DEFAULT_GAME_DIR,
        help="游戏安装目录",
    )
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="状态文件路径")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="扫描并保存候选")
    scan.add_argument("--value", type=float, required=True)
    scan.set_defaults(func=command_scan)

    refine = sub.add_parser("refine", help="用新值筛选候选")
    refine.add_argument("--value", type=float, required=True)
    refine.set_defaults(func=command_refine)

    write = sub.add_parser("write", help="写入新值")
    write.add_argument("--address", type=lambda text: int(text, 16), required=True)
    write.add_argument("--expect", type=int, required=True)
    write.add_argument("--value", type=int, required=True)
    write.set_defaults(func=command_write)

    read = sub.add_parser("read", help="读取地址")
    read.add_argument("--address", type=lambda text: int(text, 16), required=True)
    read.set_defaults(func=command_read)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
