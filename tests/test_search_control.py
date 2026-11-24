import asyncio
import threading

from search_control import SEARCH_TURN, SearchControl, SearchTurn


def test_search_budget_and_cross_backend_reuse():
    async def scenario():
        control = SearchControl({})
        token = SEARCH_TURN.set(SearchTurn("alice", 2))
        calls = []
        def fetch():
            calls.append(1)
            return "资料"
        try:
            assert await control.execute(" 猫  梗 ", "text", fetch) == "资料"
            assert await control.execute("猫 梗", "text", fetch) == "资料"
            await control.execute("另一个问题", "text", fetch)
            assert "已达上限" in await control.execute("第三个问题", "images", fetch)
            assert len(calls) == 2
        finally:
            SEARCH_TURN.reset(token)
    asyncio.run(scenario())


def test_cache_is_scoped_and_expires(monkeypatch):
    async def scenario():
        import search_control
        stamp = [10.0]
        monkeypatch.setattr(search_control.time, "monotonic", lambda: stamp[0])
        control = SearchControl({"web_search_cache_seconds": 5})
        calls = []
        def fetch():
            calls.append(1)
            return "result"
        for scope, clock in [("alice", 10), ("alice", 11), ("bob", 11), ("alice", 20)]:
            stamp[0] = clock
            token = SEARCH_TURN.set(SearchTurn(scope, 2))
            try:
                await control.execute("query", "text", fetch)
            finally:
                SEARCH_TURN.reset(token)
        assert len(calls) == 3
    asyncio.run(scenario())


def test_concurrent_duplicate_search_does_not_block_loop():
    async def scenario():
        control = SearchControl({})
        turn = SearchTurn("alice", 2)
        token = SEARCH_TURN.set(turn)
        release = threading.Event()
        calls = []
        def slow():
            calls.append(1)
            assert release.wait(2)
            return "shared"
        try:
            a = asyncio.create_task(control.execute("query", "text", slow))
            b = asyncio.create_task(control.execute("query", "text", slow))
            await asyncio.sleep(.02)
            release.set()
            assert await asyncio.gather(a, b) == ["shared", "shared"]
            assert len(calls) == turn.used == 1
        finally:
            release.set()
            SEARCH_TURN.reset(token)
    asyncio.run(scenario())


def test_failed_search_does_not_poison_future_turns():
    async def scenario():
        control = SearchControl({})
        def fail():
            raise RuntimeError("unavailable")
        first = SEARCH_TURN.set(SearchTurn("alice", 2))
        try:
            assert "搜索失败" in await control.execute("query", "text", fail)
            assert "搜索失败" in await control.execute("query", "text", lambda: "unexpected retry")
        finally:
            SEARCH_TURN.reset(first)
        second = SEARCH_TURN.set(SearchTurn("alice", 2))
        try:
            assert await control.execute("query", "text", lambda: "recovered") == "recovered"
        finally:
            SEARCH_TURN.reset(second)
    asyncio.run(scenario())
