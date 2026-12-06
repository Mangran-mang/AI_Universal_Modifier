"""联网检索公开资料，供模型在动手前确认游戏常识。"""

from universal_modifier.domain.models.search_result import SearchResult
from universal_modifier.domain.ports.web_search import WebSearchProvider

MAX_RESULTS = 8


class WebSearchService:
    """对检索后端做一层封装，负责限流和结果整理。"""

    def __init__(self, provider: WebSearchProvider | None = None) -> None:
        """注入检索后端，初始化后返回空。"""
        self._provider = provider

    @property
    def available(self) -> bool:
        """判断是否配置了检索后端，返回布尔值。"""
        return self._provider is not None

    def search(self, query: str, limit: int = 5) -> tuple[SearchResult, ...]:
        """按关键词检索公开资料，返回结果元组。"""
        if self._provider is None:
            raise ValueError("当前没有可用的联网检索后端")
        return self._provider.search(query, max(1, min(limit, MAX_RESULTS)))

    @staticmethod
    def format_results(query: str, results: tuple[SearchResult, ...]) -> str:
        """把检索结果整理成可读文本，返回字符串。"""
        if not results:
            return f"没有检索到「{query}」的相关资料。"
        lines = [f"「{query}」的检索结果（网上说法，只作线索）："]
        for index, item in enumerate(results, start=1):
            title = item.title or "（无标题）"
            lines.append(f"{index}. {title}")
            if item.snippet:
                lines.append(f"   摘要：{item.snippet[:200]}")
            if item.url:
                lines.append(f"   链接：{item.url[:160]}")
        return "\n".join(lines)
