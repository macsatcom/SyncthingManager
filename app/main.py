from pathlib import Path
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.bus import EventBus
from app.db import InstanceStore
from app.listener import start_listener, stop_listener
from app.routes import instances as instances_routes
from app.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    store = InstanceStore(settings.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for i in store.list():
            await start_listener(app, i)
        try:
            yield
        finally:
            for iid in list(app.state.listeners):
                await stop_listener(app, iid)

    app = FastAPI(title="SyncthingManager", lifespan=lifespan)
    app.state.settings = settings
    app.state.store = store
    app.state.bus = EventBus()
    app.state.listeners = {}

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")
    app.include_router(instances_routes.router)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/instances")

    return app


if __name__ == "__main__":
    s = Settings()
    os.makedirs(os.path.dirname(s.db_path) or ".", exist_ok=True)
    uvicorn.run(create_app(s), host="0.0.0.0", port=s.port)
