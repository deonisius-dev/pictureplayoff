"""Starlette application factory."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import __version__, config, i18n
from .context import AppContext
from .events import SETTINGS
from .web import api, sse
from .web.common import OriginCheckMiddleware

log = logging.getLogger(__name__)

INDEX_FILE = config.STATIC_DIR / "index.html"
# Worker threads for the blocking AI calls (asyncio.to_thread). Python's default is min(32, cores + 4): a custom AI
# whose server takes one request at a time keeps a thread waiting per request, and ten players' pictures would hold
# most of them while the chat waits for one.
WORKER_THREADS = 64
CUSTOM_AI_WATCH_SECONDS = 2.0  # how often the custom AI folder is looked at, so Settings shows its checks at once
INDEX_TEXT = re.compile(r"\{\{t:(.+?)\}\}")


class WorkerThreads(ThreadPoolExecutor):
    """The worker threads, which nobody waits for once the game stops: an AI call can't be interrupted, and its answer
    can take minutes. (Ctrl+C with a picture under way used to leave the game hanging for up to 5 of them.)"""

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        super().shutdown(wait=False, cancel_futures=True)


def _index_html(lang: str = i18n.DEFAULT) -> str:
    # Asset URLs carry the version so browsers fetch fresh files after an upgrade. The few words the page
    # shows before the app starts ({{t:...}}) are in the language this browser picked.
    page = INDEX_FILE.read_text(encoding="utf-8").replace("{{VERSION}}", __version__).replace("{{LANG}}", lang)
    return INDEX_TEXT.sub(lambda match: html.escape(i18n.translate_text(match.group(1), lang)), page)


async def spa(request: Request) -> Response:
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Not found."}, status_code=404)
    page = _index_html(i18n.request_language(request))
    return Response(page, media_type="text/html", headers={"Cache-Control": "no-cache"})


class AppStaticFiles(StaticFiles):
    """Static files that browsers re-validate (code, the tour's pictures) or cache for long (fonts, images, media)."""

    def __init__(self, *args, immutable: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.immutable = immutable

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if self.immutable:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path.endswith((".js", ".css", ".html", ".webmanifest", ".json")):  # code and translations
            response.headers["Cache-Control"] = "no-cache"
        elif path.replace(os.sep, "/").startswith("tour/"):
            # tools/tour.py paints a picture again under its old name: kept for a week, the old picture showed under the
            # new one's words and votes (2026-12-10)
            response.headers["Cache-Control"] = "no-cache"
        else:
            response.headers["Cache-Control"] = "public, max-age=604800"
        return response


async def watch_custom_ai(ctx: AppContext) -> None:
    """Refresh the custom AI folder's game files once, then tell the Settings page whenever the folder or its checks
    change: the check command and the host's coding agent work outside the game."""
    from .custom_ai.folder import refresh

    custom = ctx.providers.custom
    try:
        await asyncio.to_thread(refresh, custom, ctx.paths.data)
    except Exception as exc:  # the folder's game files can wait for the next start
        log.warning("Couldn't refresh the custom AI folder's files: %s", exc)
    def look() -> tuple:
        custom.loaded()  # a changed adapter loads here, in a worker thread, before a screen asks for it
        return custom.fingerprint()

    seen = None
    while True:
        try:
            current = await asyncio.to_thread(look)
        except Exception as exc:
            log.debug("Couldn't look at the custom AI folder: %s", exc)
            current = seen
        if seen is not None and current != seen:
            ctx.hub.publish(SETTINGS)
        seen = current
        await asyncio.sleep(CUSTOM_AI_WATCH_SECONDS)


async def favicon(_request: Request) -> Response:
    return FileResponse(config.STATIC_DIR / "img" / "icon.svg", media_type="image/svg+xml")


def create_app(data_dir: str | None = None, environ: dict[str, str] | None = None) -> Starlette:
    paths = config.Paths.from_data_dir(data_dir)
    ctx = AppContext.build(paths, environ)
    ctx.port = int(os.environ.get("PICTUREPLAYOFF_PORT", "8000") or 8000)

    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        loop.set_default_executor(WorkerThreads(max_workers=WORKER_THREADS, thread_name_prefix="worker"))
        ctx.hub.bind_loop(loop)
        watcher = asyncio.create_task(watch_custom_ai(ctx))
        ctx.rooms.start()
        ctx.lounge.start()
        ctx.characters.start()
        ctx.updates.start()
        log.info("PicturePlayoff %s ready (data folder: %s)", __version__, paths.data)
        try:
            yield
        finally:
            watcher.cancel()
            await ctx.updates.stop()
            await ctx.rooms.shutdown()
            await ctx.memories.shutdown()
            await ctx.characters.shutdown()
            await ctx.art_styles.shutdown()
            await ctx.lounge.shutdown()
            ctx.db.close()

    routes = [
        *api.ROUTES,
        *sse.ROUTES,
        Route("/favicon.ico", favicon),
        Mount("/static", app=AppStaticFiles(directory=str(config.STATIC_DIR)), name="static"),
        Mount("/media", app=AppStaticFiles(directory=str(paths.media), check_dir=False, immutable=True), name="media"),
        Route("/{path:path}", spa),
    ]
    app = Starlette(
        routes=routes,
        middleware=[Middleware(OriginCheckMiddleware), Middleware(GZipMiddleware, minimum_size=1024)],
        lifespan=lifespan,
    )
    app.state.ctx = ctx
    return app
