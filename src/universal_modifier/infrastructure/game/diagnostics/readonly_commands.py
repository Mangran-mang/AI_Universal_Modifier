"""执行固定参数的只读诊断命令并写入审计日志。"""

import json
import locale
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from universal_modifier.domain.models.diagnostic import DiagnosticCommand, DiagnosticResult

SEARCH_PATTERNS = (
    "*.txt",
    "*.ini",
    "*.cfg",
    "*.conf",
    "*.json",
    "*.xml",
    "*.yaml",
    "*.yml",
    "*.log",
    "*.lua",
    "*.md",
)


class ReadOnlyDiagnosticRunner:
    """只允许目录树和文本搜索，禁止模型传入任意程序和参数。"""

    def __init__(
        self,
        audit_path: Path,
        timeout_seconds: int = 8,
        max_output_characters: int = 60000,
    ) -> None:
        """设置审计文件、超时和输出上限，初始化后返回空。"""
        self._audit_path = audit_path
        self._timeout_seconds = timeout_seconds
        self._max_output_characters = max_output_characters

    def run(
        self,
        command: DiagnosticCommand,
        game_directory: Path,
        query: str = "",
    ) -> DiagnosticResult:
        """在游戏目录执行固定只读命令，返回受限输出并记录审计。"""
        if os.name != "nt":
            raise RuntimeError("只读诊断命令目前只支持 Windows")
        directory = game_directory.resolve()
        if not directory.is_dir():
            raise ValueError("游戏目录不存在")

        program, arguments = self._build_command(command, directory, query)
        started = time.perf_counter()
        exit_code = -1
        output = ""
        try:
            completed = subprocess.run(
                [str(program), *arguments],
                cwd=str(directory),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self._timeout_seconds,
                shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            exit_code = completed.returncode
            encoding = locale.getpreferredencoding(False) or "utf-8"
            stdout_text = completed.stdout.decode(encoding, errors="replace")
            stderr_text = completed.stderr.decode(encoding, errors="replace")
            output = stdout_text.strip()
            if stderr_text.strip():
                output = f"{output}\n[错误输出]\n{stderr_text.strip()}".strip()
        except subprocess.TimeoutExpired:
            exit_code = -1
            output = f"命令执行超过 {self._timeout_seconds} 秒，已终止。"
        duration_ms = int((time.perf_counter() - started) * 1000)
        if len(output) > self._max_output_characters:
            output = output[: self._max_output_characters] + "\n[输出过长，已截断]"
        result = DiagnosticResult(
            command=command,
            exit_code=exit_code,
            output=output or "命令没有输出。",
            duration_ms=duration_ms,
        )
        self._write_audit(result, directory, query)
        return result

    def _build_command(
        self,
        command: DiagnosticCommand,
        directory: Path,
        query: str,
    ) -> tuple[Path, list[str]]:
        """根据命令标识构造固定程序和参数，返回命令与参数列表。"""
        system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
        if command is DiagnosticCommand.DIRECTORY_TREE:
            program = system32 / "tree.com"
            arguments = [str(directory), "/F", "/A"]
        elif command is DiagnosticCommand.SEARCH_TEXT:
            if not query or any(character in query for character in "\r\n\x00"):
                raise ValueError("搜索内容无效")
            program = system32 / "findstr.exe"
            arguments = ["/S", "/N", "/I", f"/C:{query}", *SEARCH_PATTERNS]
        else:
            raise ValueError("不支持的诊断命令")
        if not program.is_file():
            raise RuntimeError(f"找不到 Windows 诊断命令：{program.name}")
        return program, arguments

    def _write_audit(
        self,
        result: DiagnosticResult,
        directory: Path,
        query: str,
    ) -> None:
        """把命令执行摘要追加到审计日志，写入后返回空。"""
        entry = {
            "时间": datetime.now(UTC).isoformat(),
            "命令": result.command.value,
            "搜索词": query,
            "目录": str(directory),
            "退出码": result.exit_code,
            "耗时毫秒": result.duration_ms,
            "输出字符数": len(result.output),
        }
        try:
            self._audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self._audit_path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            return
