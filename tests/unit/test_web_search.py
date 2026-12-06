"""联网检索服务与解析的测试（不访问网络）。"""

import unittest

from universal_modifier.application.services.web_search_service import WebSearchService
from universal_modifier.domain.models.search_result import SearchResult
from universal_modifier.infrastructure.search.bing import BingSearch
from universal_modifier.infrastructure.search.composite import CompositeSearch
from universal_modifier.infrastructure.search.duckduckgo import DuckDuckGoSearch


class _FakeProvider:
    """返回固定结果的检索后端。"""

    key = "fake"
    label = "假检索"

    def __init__(self, results=()) -> None:
        """保存预设结果，初始化后返回空。"""
        self.results = results
        self.calls = 0

    def search(self, query: str, limit: int = 5):
        """返回预设结果并记录调用。"""
        self.calls += 1
        return tuple(self.results)[:limit]


class WebSearchServiceTest(unittest.TestCase):
    """验证检索封装与结果整理。"""

    def test_returns_provider_results(self) -> None:
        """检查结果原样返回，并返回空。"""
        provider = _FakeProvider([SearchResult("标题", "https://a", "摘要")])
        service = WebSearchService(provider)
        self.assertTrue(service.available)
        results = service.search("Brotato 金币 类型")
        self.assertEqual(results[0].title, "标题")

    def test_without_provider_raises(self) -> None:
        """检查没有后端时抛出可读错误，并返回空。"""
        service = WebSearchService()
        self.assertFalse(service.available)
        with self.assertRaises(ValueError) as context:
            service.search("x")
        self.assertIn("没有可用的联网检索", str(context.exception))

    def test_limit_is_capped(self) -> None:
        """检查结果数量受上限约束，并返回空。"""
        provider = _FakeProvider([SearchResult(f"t{i}", "u") for i in range(20)])
        results = WebSearchService(provider).search("x", limit=99)
        self.assertLessEqual(len(results), 8)

    def test_format_contains_title_and_link(self) -> None:
        """检查整理后的文本包含标题与链接，并返回空。"""
        text = WebSearchService.format_results(
            "Brotato",
            (SearchResult("Brotato 角色属性", "https://wiki", "金币是整数"),),
        )
        self.assertIn("Brotato 角色属性", text)
        self.assertIn("https://wiki", text)
        self.assertIn("只作线索", text)

    def test_format_empty(self) -> None:
        """检查无结果时给出明确说明，并返回空。"""
        self.assertIn("没有检索到", WebSearchService.format_results("x", ()))


class BingParseTest(unittest.TestCase):
    """验证 Bing 结果页解析（用固定片段，不联网）。"""

    def test_parses_block(self) -> None:
        """检查能从 b_algo 片段里取出标题、链接与摘要，并返回空。"""
        body = (
            '<li class="b_algo"><h2><a href="https://wiki.com/b">Brotato <strong>Wiki</strong></a></h2>'
            "<p>金币是整数。</p></li>"
            '<li class="b_algo"><h2><a href="https://other.com">另一条</a></h2></li>'
        )
        results = BingSearch._parse(body, 5)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].title, "Brotato Wiki")
        self.assertEqual(results[0].url, "https://wiki.com/b")
        self.assertEqual(results[0].snippet, "金币是整数。")
        self.assertEqual(results[1].title, "另一条")

    def test_skips_blocks_without_link(self) -> None:
        """检查没有链接的块会被跳过，并返回空。"""
        body = '<li class="b_algo"><p>没有链接</p></li>'
        self.assertEqual(BingSearch._parse(body, 5), ())


class CompositeSearchTest(unittest.TestCase):
    """验证多后端串联。"""

    def test_falls_back_to_second_provider(self) -> None:
        """检查第一个后端失败时改用第二个，并返回空。"""

        class Failing:
            key = "bad"
            label = "坏后端"

            def search(self, query, limit=5):
                raise ValueError("超时")

        provider = _FakeProvider([SearchResult("备用", "https://b")])
        results = CompositeSearch((Failing(), provider)).search("x")
        self.assertEqual(results[0].title, "备用")

    def test_reports_all_errors(self) -> None:
        """检查全部失败时汇总错误信息，并返回空。"""

        class Failing:
            key = "bad"
            label = "坏后端"

            def search(self, query, limit=5):
                raise ValueError("超时")

        with self.assertRaises(ValueError) as context:
            CompositeSearch((Failing(), Failing())).search("x")
        self.assertIn("坏后端", str(context.exception))


class DuckDuckGoParseTest(unittest.TestCase):
    """验证检索页解析（用固定片段，不联网）。"""

    def test_parses_results_and_unwraps_links(self) -> None:
        """检查能从片段里取出标题、真实链接与摘要，并返回空。"""
        body = (
            '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwiki.com%2Fb">'
            "Brotato <b>Wiki</b></a>"
            '<a class="result__snippet">金币是 <b>整数</b></a>'
        )
        results = DuckDuckGoSearch._parse(body, 3)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Brotato Wiki")
        self.assertEqual(results[0].url, "https://wiki.com/b")
        self.assertEqual(results[0].snippet, "金币是 整数")


if __name__ == "__main__":
    unittest.main()
