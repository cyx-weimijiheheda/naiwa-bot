import asyncio
from types import SimpleNamespace

from bridge import Bridge, MessageBuffer
from proactive import proactive_tick


def test_new_message_during_reply_is_processed_without_another_message():
    async def scenario():
        bridge = Bridge.__new__(Bridge)
        bridge.buffers = {}
        bridge.buffer_tasks = {}
        processed = []
        second_done = asyncio.Event()
        first = MessageBuffer("alice", {})
        first.add_text("first")
        second = MessageBuffer("alice", {})
        second.add_text("second")
        async def process(user, buf):
            processed.append(buf.compose())
            if buf is first:
                # Reproduce message arrival while the previous task is inside the model call.
                bridge.buffers[user] = second
            else:
                second_done.set()
        bridge._process_buffer = process
        bridge.buffers["alice"] = first
        bridge.buffer_tasks["alice"] = asyncio.create_task(bridge._wait_and_process("alice", first))
        await bridge.buffer_tasks["alice"]
        await asyncio.wait_for(second_done.wait(), 1)
        assert processed == ["first", "second"]
        assert not bridge.buffers
        assert not bridge.buffer_tasks
    asyncio.run(scenario())


def test_proactive_repairs_orphan_buffer_and_does_not_spam(caplog, tmp_path):
    async def scenario():
        import logging
        caplog.set_level(logging.INFO)
        started = asyncio.Event()
        release = asyncio.Event()
        async def wait(user, buf):
            started.set()
            await release.wait()
        bridge = SimpleNamespace(
            cfg={"proactive_enabled": True, "full_access_qq": ["alice", "bob"], "proactive_trending_enabled": False},
            ws=object(), busy_users=set(), buffers={"alice": object()}, buffer_tasks={},
            timetable_path=tmp_path / "missing.json", _wait_and_process=wait,
            store=SimpleNamespace(is_persona=lambda user: False),
        )
        await proactive_tick(bridge)
        await started.wait()
        for _ in range(8):
            await proactive_tick(bridge)
        assert sum("暂缓主动消息" in r.message for r in caplog.records) == 1
        assert sum("恢复消息队列" in r.message for r in caplog.records) == 1
        release.set()
        await bridge.buffer_tasks["alice"]
    asyncio.run(scenario())
