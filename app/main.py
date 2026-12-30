import asyncio
import logging
import mimetypes
import sys
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from app.api.routes import cameras_changed, router
from app.cameras.manager import CameraManager
from app.config import ROOT, settings
from app.db.session import init_db
from app.events.hub import Hub
from app.labels import NoImage
from app.match.service import MatchService, NotFound
from app.match.state import NotAllowed

# Windows can have a wrong type for .js in its registry.
mimetypes.add_type("text/javascript", ".js")


class SameOriginOnly:
    """Stops other websites open in the browser from controlling the app."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = dict(scope["headers"])
            origin = headers.get(b"origin", b"").decode("latin-1")
            host = headers.get(b"host", b"").decode("latin-1")
            if origin and urlsplit(origin).netloc != host:
                if scope["type"] == "websocket":
                    await receive()
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse({"detail": "Wrong origin"}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.video_dir.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(init_db)
    hub = Hub()
    hub.attach(asyncio.get_running_loop())
    cameras = CameraManager(on_status=lambda: cameras_changed(app))
    matches = MatchService(cameras, hub)
    app.state.hub, app.state.cameras, app.state.matches = hub, cameras, matches
    await asyncio.to_thread(matches.start)
    await asyncio.to_thread(cameras.start_enabled)
    print(f"\n  Open http://localhost:{settings.port} in your browser. Press Ctrl+C here to stop.\n", flush=True)
    yield
    await asyncio.to_thread(matches.stop)
    await asyncio.to_thread(cameras.stop_all)


app = FastAPI(title="Arm wrestling referee assistant", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(SameOriginOnly)
app.include_router(router)


@app.exception_handler(NotAllowed)
async def not_allowed(_request: Request, exc: NotAllowed):
    return JSONResponse({"detail": str(exc)}, 409)


@app.exception_handler(NoImage)
@app.exception_handler(NotFound)
async def not_found(_request: Request, exc: NotFound | NoImage):
    return JSONResponse({"detail": str(exc)}, 404)


@app.exception_handler(OperationalError)
async def database_away(_request: Request, exc: OperationalError):
    logging.getLogger(__name__).error("Database: %s", exc.orig)
    return JSONResponse({"detail": "Not saved: the database cannot be reached. Check the internet connection and try again"}, 503)


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")


def check_database() -> None:
    """Stop with a plain message, not a long error, if PostgreSQL is not ready."""
    if not settings.database_url:
        sys.exit("No database yet. Put the address of your PostgreSQL database in .env, as DATABASE_URL=postgresql://...")
    print("\n  Connecting to the database. The first start takes longer, because it makes the tables.")
    try:
        with create_engine(settings.db_url, connect_args={"connect_timeout": 10}).connect():
            pass
    except OperationalError as exc:
        sys.exit(f"Cannot connect to PostgreSQL. Check that it is running and that DATABASE_URL in .env is right.\n{exc.orig}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    check_database()
    # An open video stream must not hold up closing the app.
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning", timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
