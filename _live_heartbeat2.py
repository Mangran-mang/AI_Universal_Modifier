"""临时脚本：写值后持续 5 秒采样，观察是否被改回以及何时改回。"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
sys.stdout.reconfigure(encoding="utf-8")

from universal_modifier.domain.models.memory_scan import MemoryValueType  # noqa: E402
from universal_modifier.domain.models.workspace import GameWorkspace  # noqa: E402
from universal_modifier.infrastructure.game.locator.game_runtime import (  # noqa: E402
    PsutilGameRuntime,
)
from universal_modifier.infrastructure.game.memory.windows_memory import (  # noqa: E402
    WindowsProcessMemory,
)

GAME_DIR = Path(r"E:\steam\steamapps\common\Meme Mayhem")
ADDRESS = 0x16AA2F43950
PROBE = 987654
DURATION = 5.0
INTERVAL = 0.02

workspace = GameWorkspace(
    name="超级键盘侠",
    executable_path=GAME_DIR / "Meme Mayhem.exe",
    directory=GAME_DIR,
)
status = PsutilGameRuntime().inspect(workspace)
if not status.running or status.process_id is None:
    print("游戏没在运行")
    raise SystemExit(1)

memory = WindowsProcessMemory()
before = memory.read(status.process_id, MemoryValueType.INT32, [ADDRESS])[0].value
print("写入前:", before)

memory.write(status.process_id, MemoryValueType.INT32, [ADDRESS], PROBE)
started = time.perf_counter()
reverted_at = None
reverted_to = None
while time.perf_counter() - started < DURATION:
    value = memory.read(status.process_id, MemoryValueType.INT32, [ADDRESS])[0].value
    if value != PROBE:
        reverted_at = (time.perf_counter() - started) * 1000
        reverted_to = value
        break
    time.sleep(INTERVAL)

if reverted_at is None:
    print(f"{DURATION:.0f} 秒内一直是 {PROBE}，没有被改回")
else:
    print(f"约 {reverted_at:.0f} 毫秒后被打回成 {reverted_to}")
