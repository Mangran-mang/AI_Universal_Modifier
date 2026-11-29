"""运行全部测试，无需手动设置 PYTHONPATH。"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    """发现并运行单元与集成测试，返回进程退出码。"""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "src"))
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for folder in ("unit", "integration"):
        suite.addTests(loader.discover(str(ROOT / "tests" / folder)))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
