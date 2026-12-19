from pathlib import Path
import logging
import os
import time
from contextlib import asynccontextmanager

import uvicorn
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.migrations import get_or_create_secret, migrate
from app.auth import COOKIE, LoginThrottle, check_token, session_key
from app.routes import auth as auth_routes, stats as stats_routes

from app.bus import EventBus
from app.db import InstanceStore
from app.listener import start_listener, stop_listener
from app.routes import config_edit as config_edit_routes, settings_edit as settings_edit_routes, errors as errors_routes, instances as instances_routes, overview as overview_routes, pending as pending_routes, wizard as wizard_routes, sse as sse_routes, notifications as notifications_routes
from app.settings import Settings
from app.notify.channels import Dispatcher, UIChannel
from app.notify.runner import NotifyRunner
from app.notify.store import NotifyStore
from app.stats.sampler import StatsSampler
from app.stats.store import StatsStore


PUBLIC_PATHS = {"/login", "/healthz"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    migrate(settings.db_path)
    store = InstanceStore(settings.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for i in store.list():
            await start_listener(app, i)
        runner = NotifyRunner(app, app.state.notify, Dispatcher({"ui": UIChannel(app.state.notify)}))
        await runner.start()
        sampler = StatsSampler(app, app.state.stats)
        await sampler.start()
        try:
            yield
        finally:
            await sampler.stop()
            await runner.stop()
            for iid in list(app.state.listeners):
                await stop_listener(app, iid)

    app = FastAPI(title="SyncthingManager", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.store = store
    app.state.bus = EventBus()
    app.state.notify = NotifyStore(settings.db_path)
    app.state.stats = StatsStore(settings.db_path)
    app.state.listeners = {}
    app.state.wizard_plans = {}

    app.state.session_secret = get_or_create_secret(settings.db_path)
    app.state.session_key = session_key(app.state.session_secret, settings.password or "")
    app.state.login_throttle = LoginThrottle()

    @app.middleware("http")
    async def auth_guard(request: Request, call_next):
        path = request.url.path
        if (settings.password and path not in PUBLIC_PATHS and not path.startswith("/static/")
                and not check_token(app.state.session_key, request.cookies.get(COOKIE), time.time())):
            if request.headers.get("hx-request"):
                return Response(status_code=401, headers={"HX-Redirect": "/login"})
            if path.startswith("/events"):
                return Response(status_code=401)
            target = path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(f"/login?next={quote(target, safe='/')}", status_code=303)
        return await call_next(request)

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            h = request.headers
            origin = h.get("origin")
            if h.get("sec-fetch-site") == "cross-site" or (
                    origin is not None and urlsplit(origin).netloc != h.get("host")):
                return PlainTextResponse("Cross-origin request rejected", status_code=403)
        return await call_next(request)

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "version": __version__}

    app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")
    app.include_router(auth_routes.router)
    app.include_router(instances_routes.router)

    app.include_router(overview_routes.router)
    app.include_router(sse_routes.router)
    app.include_router(config_edit_routes.router)
    app.include_router(settings_edit_routes.router)
    app.include_router(pending_routes.router)
    app.include_router(errors_routes.router)
    app.include_router(wizard_routes.router)
    app.include_router(notifications_routes.router)
    app.include_router(stats_routes.router)

    return app


def main() -> None:
    s = Settings()
    logging.basicConfig(level=s.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if s.log_level.upper() != "DEBUG":
        logging.getLogger("httpx").setLevel(logging.WARNING)
    if not s.password:
        raise SystemExit("SM_PASSWORD is not set; refusing to start without a UI password (see .env.example)")
    os.makedirs(os.path.dirname(s.db_path) or ".", exist_ok=True)
    uvicorn.run(create_app(s), host=s.host, port=s.port, proxy_headers=True,
                forwarded_allow_ips=s.forwarded_allow_ips, log_level=s.log_level.lower())


if __name__ == "__main__":
    main()
