"""单轮模型和工具调用统计，不记录参数、消息和返回内容。"""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from time import perf_counter

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage


@dataclass(frozen=True, slots=True)
class TurnMetrics:
    elapsed: float
    model_seconds: float
    tool_seconds: float
    model_calls: int
    tool_calls: int
    repeats: int
    input_tokens: int | None
    output_tokens: int | None

    def summary(self) -> str:
        usage = "Token 未返回"
        if self.input_tokens is not None and self.output_tokens is not None:
            usage = f"输入 {self.input_tokens:,} · 输出 {self.output_tokens:,} Token"
        return f"本轮 {self.elapsed:.1f} 秒  ·  工具 {self.tool_calls} 次  ·  {usage}"

    def details(self) -> str:
        return (
            f"模型 {self.model_calls} 次，累计 {self.model_seconds:.1f} 秒\n"
            f"工具 {self.tool_calls} 次，累计 {self.tool_seconds:.1f} 秒，重复参数 {self.repeats} 次\n"
            "并行调用分别计时。工具耗时含等待确认的时间。"
        )


class TurnMeter(BaseCallbackHandler):
    run_inline = True

    def __init__(self):
        self._start = perf_counter()
        self._lock = Lock()
        self._starts = {}
        self._durations = Counter()
        self._counts = Counter()
        self._seen = set()

    def _begin(self, kind, run_id):
        self._starts[run_id] = (kind, perf_counter())
        self._counts[kind] += 1

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        with self._lock:
            self._begin("model", run_id)

    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        signature = sha256(str(input_str).encode("utf-8", errors="replace")).digest()
        with self._lock:
            self._seen.add(((serialized or {}).get("name"), signature))
            self._begin("tool", run_id)

    def _finish(self, result, *, run_id, **kwargs):
        with self._lock:
            started = self._starts.pop(run_id, None)
            if started:
                kind, at = started
                self._durations[kind] += perf_counter() - at

    on_llm_end = on_llm_error = on_tool_end = on_tool_error = _finish

    def snapshot(self, messages) -> TurnMetrics:
        # 最终消息中每次模型返回只出现一次，流式分片不能再次累加。
        replies = [item for item in messages if isinstance(item, AIMessage)]
        usages = [item.usage_metadata for item in replies]
        with self._lock:
            calls = max(len(replies), self._counts["model"])
            complete = bool(usages) and len(usages) == calls and all(usages)
            return TurnMetrics(
                elapsed=perf_counter() - self._start,
                model_seconds=self._durations["model"],
                tool_seconds=self._durations["tool"],
                model_calls=calls,
                tool_calls=self._counts["tool"],
                repeats=self._counts["tool"] - len(self._seen),
                input_tokens=sum(item["input_tokens"] for item in usages) if complete else None,
                output_tokens=sum(item["output_tokens"] for item in usages) if complete else None,
            )
