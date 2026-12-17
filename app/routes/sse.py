import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

router = APIRouter()


async def event_stream(bus, keepalive: float = 15):
    q = bus.subscribe()
    try:
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), keepalive)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
                continue
            yield f"event: {msg['type']}\ndata: {json.dumps(msg)}\n\n"
    finally:
        bus.unsubscribe(q)


@router.get("/events/stream")
async def stream(request: Request):
    return StreamingResponse(
        event_stream(request.app.state.bus), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
