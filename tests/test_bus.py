from app.bus import EventBus


async def test_bus_fanout():
    b = EventBus()
    q1, q2 = b.subscribe(), b.subscribe()
    b.publish({"instance_id": 1, "type": "state", "data": {}})
    assert q1.get_nowait()["type"] == "state"
    assert q2.get_nowait()["instance_id"] == 1
    b.unsubscribe(q1)
    b.publish({"instance_id": 2, "type": "x", "data": {}})
    assert q1.empty() and q2.get_nowait()["instance_id"] == 2


async def test_bus_drops_oldest_when_full():
    b = EventBus(maxsize=2)
    q = b.subscribe()
    for i in range(4):
        b.publish({"instance_id": i, "type": "t", "data": {}})
    assert [q.get_nowait()["instance_id"], q.get_nowait()["instance_id"]] == [2, 3]
