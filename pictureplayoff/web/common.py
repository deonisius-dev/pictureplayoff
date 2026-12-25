"""Request helpers: sessions, admin rights, JSON bodies and error responses."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import i18n
from ..context import AppContext
from ..game import GameError
from ..i18n import Msg
from ..library import LibraryError, VoiceRoomNeeded
from ..media import MediaError
from ..netinfo import is_own_address
from ..util import new_token

log = logging.getLogger(__name__)

SESSION_COOKIE = "pp_session"
ADMIN_COOKIE = "pp_admin"
SESSION_MAX_AGE = 60 * 60 * 24 * 365
ADMIN_MAX_AGE = 60 * 60 * 12

Model = TypeVar("Model", bound=BaseModel)
Handler = Callable[[Request], Awaitable[Response]]


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def ctx_of(request: Request) -> AppContext:
    return request.app.state.ctx


# ------------------------------------------------------------------- sessions
def session_hash(token: str | None) -> str | None:
    if not token:
        return None
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def read_session(request: Request) -> str | None:
    return session_hash(request.cookies.get(SESSION_COOKIE))


def ensure_session(request: Request) -> tuple[str, str | None]:
    """Return ``(session_hash, new_token_or_None)``. Call ``attach_session`` with the token."""
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        return session_hash(token) or "", None
    token = new_token()
    return session_hash(token) or "", token


def attach_session(response: Response, token: str | None) -> Response:
    if token:
        response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_MAX_AGE, httponly=True, samesite="lax")
    return response


# ---------------------------------------------------------------------- admin
_admin_tokens: dict[str, float] = {}


def trust_network(request: Request) -> bool:
    """PICTUREPLAYOFF_TRUST_NETWORK=1 gives everyone on the network admin rights (private networks only)."""
    return ctx_of(request).settings.env_flag("PICTUREPLAYOFF_TRUST_NETWORK")


def is_local(request: Request) -> bool:
    return is_own_address(request.client.host if request.client else None)


def host_is_trusted(request: Request) -> bool:
    """Guard against DNS rebinding: a page counts as "on this computer" only when it was opened
    by IP address, ``localhost`` or this computer's own name (or a name in PICTUREPLAYOFF_ALLOWED_HOSTS)."""
    host = request.headers.get("host", "").strip().lower()
    if host.startswith("["):
        name = host[1 : host.find("]")]
    else:
        name = host.rsplit(":", 1)[0]
    name = name.rstrip(".")
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    machine = socket.gethostname().lower().rstrip(".")
    short = machine.split(".")[0]
    if name in {"localhost", machine, short, f"{short}.local", f"{short}.lan", f"{short}.home"}:
        return True
    extra = ctx_of(request).settings.env.get("PICTUREPLAYOFF_ALLOWED_HOSTS", "")
    return name in {item.strip().lower() for item in extra.split(",") if item.strip()}


def is_admin(request: Request) -> bool:
    if trust_network(request) or (is_local(request) and host_is_trusted(request)):
        return True
    token = request.cookies.get(ADMIN_COOKIE)
    expires = _admin_tokens.get(token or "")
    return bool(expires and expires > time.time())


def grant_admin(response: Response) -> None:
    token = new_token()
    _admin_tokens[token] = time.time() + ADMIN_MAX_AGE
    response.set_cookie(ADMIN_COOKIE, token, max_age=ADMIN_MAX_AGE, httponly=True, samesite="strict")


def on_this_computer(request: Request) -> bool:
    """Whether the request comes from the computer running the game itself: the admin PIN and a trusted network
    don't count. Turning on what runs code from its disk (Custom AI) needs this."""
    return is_local(request) and host_is_trusted(request)


def require_this_computer(request: Request) -> None:
    if not on_this_computer(request):
        raise ApiError(Msg("Do this on the computer running PicturePlayoff."), 403)


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise ApiError(
            "Only the computer running PicturePlayoff can change this. Unlock with the admin PIN to edit from here.",
            403,
        )


# ---------------------------------------------------------------------- input
async def parse_body(request: Request, model: type[Model]) -> Model:
    raw = await request.body()
    payload: Any = {}
    if raw.strip():
        # Only real JSON requests: an HTML form can't send this content type cross-site.
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise ApiError("Send the request body as JSON.", 415)
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise ApiError("The request body must be JSON.") from exc
    try:
        return model.model_validate(payload if payload is not None else {})
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(part) for part in first.get("loc", ()))
        message = first.get("msg", "Invalid request.")
        detail = f"{field}: {message}" if field else message  # pydantic's own (English) words
        raise ApiError(detail) from exc


class LocalJSONResponse(JSONResponse):
    """JSON in the language of the browser that asked (``i18n.current``): every ``Msg`` in it is translated."""

    def render(self, content: Any) -> bytes:
        return super().render(i18n.localize(content))


def ok(data: Any = None, status: int = 200) -> JSONResponse:
    return LocalJSONResponse({"ok": True} if data is None else data, status_code=status)


def problem(message: Any, status: int = 400) -> JSONResponse:
    """A refused request: ``{"detail": "..."}`` in the language of the browser that sent it."""
    return JSONResponse({"detail": i18n.translate_text(message)}, status_code=status)


def api(handler: Handler) -> Handler:
    """Turn expected errors into friendly JSON responses, in the language the browser asked for."""

    async def wrapper(request: Request) -> Response:
        language = i18n.current.set(i18n.request_language(request))
        try:
            return await handler(request)
        except ApiError as exc:
            return problem(str(exc), exc.status)
        except VoiceRoomNeeded as exc:  # the voice account is full: the browser asks which voices may go
            return LocalJSONResponse({"detail": i18n.translate_text(str(exc)), "voiceRoom": exc.view()}, status_code=409)
        except (GameError, LibraryError, MediaError) as exc:
            return problem(str(exc), 400)
        except Exception:  # pragma: no cover - last resort
            log.exception("Unhandled error on %s %s", request.method, request.url.path)
            return problem(i18n.Msg("Something went wrong on the server. Its log has the details."), 500)
        finally:
            i18n.current.reset(language)

    wrapper.__name__ = handler.__name__
    return wrapper


class OriginCheckMiddleware:
    """Block cross-site form posts: unsafe requests must come from this server's own pages."""

    SAFE = {"GET", "HEAD", "OPTIONS"}

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in self.SAFE:
            headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
            origin = headers.get("origin")
            host = headers.get("host", "")
            # "null" comes from sandboxed frames and file pages, never from our own pages.
            if origin and (origin == "null" or urlsplit(origin).netloc != host):
                response = JSONResponse({"detail": "Cross-site request blocked."}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
