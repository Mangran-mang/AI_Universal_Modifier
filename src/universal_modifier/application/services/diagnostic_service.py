"""供 AI 工具调用的游戏目录只读诊断服务。"""

from universal_modifier.domain.models.diagnostic import DiagnosticCommand, DiagnosticResult
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.diagnostics import DiagnosticRunner


class DiagnosticService:
    """限制可用命令并校验搜索词，避免模型传入任意命令。"""

    def __init__(self, workspace: GameWorkspace, runner: DiagnosticRunner) -> None:
        """注入当前游戏和只读命令执行器，初始化后返回空。"""
        self._workspace = workspace
        self._runner = runner

    def run(self, command: str, query: str = "") -> DiagnosticResult:
        """执行允许的只读诊断命令，返回命令输出。"""
        try:
            diagnostic_command = DiagnosticCommand(command)
        except ValueError:
            raise ValueError("只支持 directory_tree 和 search_text 两种只读命令") from None

        normalized_query = query.strip()
        if diagnostic_command is DiagnosticCommand.SEARCH_TEXT:
            if not normalized_query:
                raise ValueError("文本搜索需要提供要查找的内容")
            if len(normalized_query) > 80:
                raise ValueError("搜索内容不能超过 80 个字符")
            if any(character in normalized_query for character in "\r\n\x00"):
                raise ValueError("搜索内容不能包含换行或空字符")

        if not self._workspace.directory.is_dir():
            raise ValueError("当前游戏目录不存在，请重新选择游戏")
        return self._runner.run(
            diagnostic_command,
            self._workspace.directory,
            normalized_query,
        )
