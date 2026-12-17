import os

import uvicorn
from fastapi import FastAPI

from app.db import InstanceStore
from app.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="SyncthingManager")
    app.state.settings = settings
    app.state.store = InstanceStore(settings.db_path)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app


if __name__ == "__main__":
    s = Settings()
    os.makedirs(os.path.dirname(s.db_path) or ".", exist_ok=True)
    uvicorn.run(create_app(s), host="0.0.0.0", port=s.port)
