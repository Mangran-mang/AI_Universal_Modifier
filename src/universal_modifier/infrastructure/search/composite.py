"""按顺序尝试多个检索后端，第一个成功的即返回。"""

from universal_modifier.domain.models.search_result import SearchResult
from universal_modifier.domain.ports.web_search import WebSearchProvider


class CompositeSearch:
    """把多个检索后端串起来，任何一个可用即可。"""

    key = "composite"
    label = "多后端检索"

    def __init__(self, providers: tuple[WebSearchProvider, ...]) -> None:
        """按优先级注入后端，初始化后返回空。"""
        self._providers = providers

    def search(self, query: str, limit: int = 5) -> tuple[SearchResult, ...]:
        """依次尝试各后端，返回第一个有结果的内容。"""
        errors: list[str] = []
        for provider in self._providers:
            try:
                results = provider.search(query, limit)
            except ValueError as error:
                errors.append(f"{provider.label}：{error}")
                continue
            if results:
                return results
        if errors:
            raise ValueError("；".join(errors))
        return ()
