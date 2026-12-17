import asyncio


class EventBus:
    def __init__(self, maxsize: int = 256):
        self.maxsize = maxsize
        self._subs: list[asyncio.Queue] = []

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=self.maxsize)
        self._subs.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subs:
            self._subs.remove(q)

    def publish(self, msg: dict) -> None:
        for q in list(self._subs):
            while True:
                try:
                    q.put_nowait(msg)
                    break
                except asyncio.QueueFull:
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
