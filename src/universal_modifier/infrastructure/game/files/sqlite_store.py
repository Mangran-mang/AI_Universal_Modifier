"""只读探测并安全更新 SQLite 存档。

只支持普通列（INTEGER / REAL / TEXT）；BLOB 列和加密数据库一律拒绝。
"""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from universal_modifier.domain.models.sqlite_target import (
    SqliteColumn,
    SqliteDatabaseInfo,
    SqliteTableInfo,
)

SQLITE_HEADER = b"SQLite format 3\x00"


class SqliteError(ValueError):
    """SQLite 存档相关的可读错误。"""


def is_sqlite_file(path: Path) -> bool:
    """检查文件头是否为标准 SQLite，返回布尔值。"""
    try:
        with path.open("rb") as file:
            return file.read(len(SQLITE_HEADER)) == SQLITE_HEADER
    except OSError:
        return False


def inspect_database(path: Path, max_tables: int = 40) -> SqliteDatabaseInfo:
    """只读探测数据库结构，返回探测结果。"""
    if not is_sqlite_file(path):
        return SqliteDatabaseInfo(
            path=path,
            is_sqlite=False,
            message="文件头不是 SQLite 格式，可能被加密或不是数据库",
        )
    try:
        with closing(_connect_readonly(path)) as conn:
            tables: list[SqliteTableInfo] = []
            for name in _list_tables(conn)[:max_tables]:
                columns = _describe_columns(conn, name)
                count = _count_rows(conn, name)
                tables.append(
                    SqliteTableInfo(name=name, row_count=count, columns=columns)
                )
    except sqlite3.DatabaseError as error:
        return SqliteDatabaseInfo(
            path=path,
            is_sqlite=True,
            message=f"无法读取数据库结构：{error}",
        )
    return SqliteDatabaseInfo(path=path, is_sqlite=True, tables=tuple(tables))


def read_value(
    path: Path,
    table: str,
    column: str,
    key_column: str,
    key_value: str,
) -> int | float | str:
    """读取一行的字段值，返回标量。"""
    with closing(_connect_readonly(path)) as conn:
        _require_column(conn, table, column)
        _require_column(conn, table, key_column)
        row = _select_one(conn, table, column, key_column, key_value)
    value = row[0]
    if isinstance(value, bytes):
        raise SqliteError(
            f"{table}.{column} 存的是二进制数据，通用工具不能修改"
        )
    if value is None:
        raise SqliteError(f"{table}.{column} 的值是空的，不能作为数值修改")
    if not isinstance(value, (int, float, str)):
        raise SqliteError(f"{table}.{column} 的值类型不支持")
    return value


def update_value(
    path: Path,
    table: str,
    column: str,
    key_column: str,
    key_value: str,
    value: int | float | str,
    *,
    expected: int | float | str | None = None,
    backup_path: Path | None = None,
) -> None:
    """更新一行的字段值并提交，失败时抛出可读错误。"""
    try:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=2.0)
    except sqlite3.DatabaseError as error:
        raise SqliteError(f"无法打开数据库：{error}") from error
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            _require_column(conn, table, column)
            _require_column(conn, table, key_column)
            if expected is not None and _select_one(conn, table, column, key_column, key_value)[0] != expected:
                raise SqliteError("数据库在确认后发生变化，请重新预览")
            if backup_path is not None:
                backup_database(path, backup_path)
            cursor = conn.execute(
                f"UPDATE {_quote(table)} SET {_quote(column)} = ? "
                f"WHERE {_quote(key_column)} = ?",
                (value, key_value),
            )
            if cursor.rowcount != 1:
                raise SqliteError(
                    f"没有唯一命中要修改的那一行（匹配 {cursor.rowcount} 行），已停止写入"
                )
    except sqlite3.OperationalError as error:
        raise SqliteError(
            f"数据库被占用或无法写入，请先退出游戏再试：{error}"
        ) from error
    except sqlite3.DatabaseError as error:
        raise SqliteError(f"写入失败：{error}") from error
    finally:
        conn.close()


def backup_database(path: Path, target: Path) -> Path:
    """用独立只读连接合并 WAL，生成无需附属文件的完整备份。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb"):
        pass
    try:
        if path.with_name(path.name + "-wal").exists():
            with closing(_connect_readonly(path)) as source, closing(sqlite3.connect(target)) as dest:
                source.backup(dest)
        else:
            shutil.copyfile(path, target)
    except (OSError, sqlite3.Error) as error:
        target.unlink(missing_ok=True)
        raise SqliteError(f"数据库备份失败，已停止写入：{error}") from error
    return target


def _connect_readonly(path: Path) -> sqlite3.Connection:
    """以只读方式打开数据库，返回连接。"""
    try:
        return sqlite3.connect(
            path.resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=1.0,
        )
    except sqlite3.DatabaseError as error:
        raise SqliteError(f"无法打开数据库：{error}") from error


def _list_tables(conn: sqlite3.Connection) -> list[str]:
    """列出用户表名，返回名称列表。"""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [str(row[0]) for row in rows]


def _describe_columns(
    conn: sqlite3.Connection,
    table: str,
) -> tuple[SqliteColumn, ...]:
    """读取表字段信息，返回字段元组。"""
    rows = conn.execute(f"PRAGMA table_info({_quote(table)})")
    return tuple(
        SqliteColumn(
            name=str(row[1]),
            declared_type=str(row[2] or ""),
            not_null=bool(row[3]),
            primary_key=bool(row[5]),
        )
        for row in rows
    )


def _count_rows(conn: sqlite3.Connection, table: str) -> int:
    """统计表行数，返回整数。"""
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {_quote(table)}").fetchone()[0])
    except sqlite3.DatabaseError:
        return 0


def _require_column(conn: sqlite3.Connection, table: str, column: str) -> None:
    """确认表和字段存在，不存在时抛出可读错误。"""
    columns = {item.name for item in _describe_columns(conn, table)}
    if not columns:
        raise SqliteError(f"数据库里没有表 {table}")
    if column not in columns and column.casefold() != "rowid":
        raise SqliteError(f"表 {table} 里没有字段 {column}")


def _select_one(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    key_column: str,
    key_value: str,
) -> tuple:
    """按主键读取一行，返回结果行。"""
    rows = conn.execute(
        f"SELECT {_quote(column)} FROM {_quote(table)} "
        f"WHERE {_quote(key_column)} = ? LIMIT 2",
        (key_value,),
    ).fetchall()
    if not rows:
        raise SqliteError(f"没有找到 {table}.{key_column} = {key_value} 的那一行")
    if len(rows) > 1:
        raise SqliteError(f"{table}.{key_column} = {key_value} 命中了多行，拒绝修改")
    return rows[0]


def _quote(identifier: str) -> str:
    """把表名或字段名安全地包成 SQL 标识符，返回字符串。"""
    if not identifier or "\x00" in identifier:
        raise SqliteError("表名或字段名不合法")
    return '"' + identifier.replace('"', '""') + '"'
