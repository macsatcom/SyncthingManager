import asyncio

import pytest

from app.bus import EventBus
from app.routes.sse import event_stream


async def test_stream_emits_bus_event_and_unsubscribes():
    bus = EventBus()
    gen = event_stream(bus, keepalive=5)
    task = asyncio.create_task(gen.__anext__())
    await asyncio.sleep(0.05)
    bus.publish({"instance_id": 1, "type": "state", "data": {}})
    chunk = await asyncio.wait_for(task, 2)
    assert chunk.startswith("event: state\n") and '"instance_id": 1' in chunk
    await gen.aclose()
    assert bus._subs == []


async def test_stream_drops_noisy_events_and_strips_payload():
    bus = EventBus()
    gen = event_stream(bus, keepalive=5)
    task = asyncio.create_task(gen.__anext__())
    await asyncio.sleep(0.05)
    bus.publish({"instance_id": 1, "type": "ItemStarted", "data": {"item": "x"}})
    bus.publish({"instance_id": 1, "type": "FolderSummary", "data": {"errors": ["e"] * 5000}})
    chunk = await asyncio.wait_for(task, 2)
    assert chunk.startswith("event: FolderSummary\n")
    assert len(chunk) < 200
    await gen.aclose()


async def test_stream_keepalive():
    bus = EventBus()
    gen = event_stream(bus, keepalive=0.05)
    assert (await asyncio.wait_for(gen.__anext__(), 2)).startswith(":")
    await gen.aclose()
