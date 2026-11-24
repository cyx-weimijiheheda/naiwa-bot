"""联网工具的单轮预算、短期缓存与重复请求合并。"""
from __future__ import annotations

import asyncio
import re
import time
from collections import OrderedDict
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class SearchTurn:
    scope: str
    limit: int
    used: int = 0
    results: dict[tuple[str, str], str] = field(default_factory=dict)


SEARCH_TURN: ContextVar[SearchTurn | None] = ContextVar("search_turn", default=None)


class SearchControl:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.cache: OrderedDict[tuple[str, str, str], tuple[float, str]] = OrderedDict()
        self.inflight: dict[tuple[str, str, str], asyncio.Task[str]] = {}

    async def execute(self, query: str, kind: str, backend: Callable[[], str]) -> str:
        normalized = re.sub(r"\s+", " ", query).strip().casefold()
        if not normalized:
            return "搜索关键词为空，请直接回答或使用具体关键词。"
        turn = SEARCH_TURN.get()
        request_key = (kind, normalized)
        key = (turn.scope if turn else "standalone", *request_key)
        if turn and request_key in turn.results:
            return turn.results[request_key]
        ttl = max(0, float(self.cfg.get("web_search_cache_seconds", 300)))
        cached = self.cache.get(key) if ttl else None
        if cached and cached[0] > time.monotonic():
            self.cache.move_to_end(key)
            if turn:
                turn.results[request_key] = cached[1]
            return cached[1]
        if key in self.inflight:
            result = await asyncio.shield(self.inflight[key])
            if turn:
                turn.results[request_key] = result
            return result
        if turn and turn.used >= turn.limit:
            return (
                f"本轮联网搜索已达上限（{turn.limit} 次）。停止继续联网和改写关键词重搜，"
                "依据已有结果与本地知识回答；仍不确定的部分明确说明。"
            )
        if turn:
            turn.used += 1

        async def perform() -> str:
            try:
                result = await asyncio.to_thread(backend)
            except Exception as exc:
                # 不把失败缓存在跨轮缓存，允许下一轮恢复；同轮相同请求不重复消耗时间。
                return f"搜索失败：{type(exc).__name__}；请使用已有资料，不要反复重试。"
            if ttl:
                self.cache[key] = (time.monotonic() + ttl, result)
                self.cache.move_to_end(key)
                while len(self.cache) > 128:
                    self.cache.popitem(last=False)
            return result

        task = asyncio.create_task(perform())
        self.inflight[key] = task
        try:
            result = await task
            if turn:
                turn.results[request_key] = result
            return result
        finally:
            self.inflight.pop(key, None)
