"""临时脚本：分析 database.dat 里的 save.dat 是什么格式。"""

import sqlite3
import sys
import zlib
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

DB = Path(r"C:\Users\xbox\AppData\LocalLow\Cr3 Studio\Meme Mayhem\database.dat")


def describe(data: bytes, label: str) -> bytes | None:
    """打印头部特征并尝试解压，返回解压结果或空值。"""
    print(f"\n[{label}] 长度 {len(data)} 字节")
    print("  头 16 字节:", data[:16].hex(" "))
    print("  可打印前缀:", repr(data[:40]))

    if data[:2] == b"\x78\x9c" or data[:2] == b"\x78\xda":
        try:
            raw = zlib.decompress(data)
            print(f"  → zlib 解压成功，{len(raw)} 字节")
            print("  → 解压后前 80 字节:", repr(raw[:80]))
            return raw
        except zlib.error as error:
            print("  → zlib 解压失败:", error)
    if data[:2] == b"\x1f\x8b":
        import gzip

        try:
            raw = gzip.decompress(data)
            print(f"  → gzip 解压成功，{len(raw)} 字节")
            return raw
        except OSError as error:
            print("  → gzip 解压失败:", error)
    return None


def main() -> int:
    """读取存档块并分析格式，返回退出码。"""
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute('SELECT "Name", "Data" FROM "FileData"').fetchall()
    finally:
        conn.close()

    for name, blob in rows:
        raw = describe(blob, str(name))
        target = raw if raw is not None else blob
        for number in (66, 154, 205, 120):
            as_int32 = number.to_bytes(4, "little", signed=True)
            as_int64 = number.to_bytes(8, "little", signed=True)
            as_text = str(number).encode()
            print(
                f"  值 {number}: int32 出现 {target.count(as_int32)} 次，"
                f"int64 {target.count(as_int64)} 次，文本 {target.count(as_text)} 次"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
