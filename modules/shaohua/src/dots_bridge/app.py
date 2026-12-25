"""ASGI composition: FastMCP owns MCP/OAuth; Starlette adds the application API."""

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .auth import PersonalOAuth
from .bridge import DotsBridge
from .config import Settings
from .errors import BridgeError
from .featherfan import OPERATE_SCOPE, FeatherfanConfig, ZhangluoOrderWatcher
from .mcp import create_mcp
from .models import MessageInput, ReceivedAcknowledgement, ReceivedQuery

MAX_REQUEST_BYTES = 300 * 1024
BODY_READ_TIMEOUT_SECONDS = 15


def _valid_host(raw_host: str, allowed_hosts: set[str]) -> bool:
    if not raw_host or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in raw_host):
        return False
    try:
        parsed = urlsplit(f"//{raw_host}")
        _ = parsed.port
    except ValueError:
        return False
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return False
    return parsed.hostname.lower() in allowed_hosts


class RequestGuard:
    """Validate Host, bound all request bodies, and reject cross-origin API requests."""

    def __init__(self, app, *, allowed_origins: set[str], allowed_hosts: set[str]):
        self.app = app
        self.allowed_origins = allowed_origins
        self.allowed_hosts = {host.lower() for host in allowed_hosts if host}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw_headers = scope["headers"]
        host_values = [v.decode("latin-1") for k, v in raw_headers if k == b"host"]
        if len(host_values) != 1 or not _valid_host(host_values[0], self.allowed_hosts):
            await JSONResponse(
                {"code": "invalid_host", "message": "Invalid host header."}, 400
            )(scope, receive, send)
            return
        origin_values = [v.decode("latin-1") for k, v in raw_headers if k == b"origin"]
        if scope["path"].startswith("/api/") and origin_values:
            if len(origin_values) != 1 or origin_values[0] not in self.allowed_origins:
                await JSONResponse(
                    {"code": "origin_rejected", "message": "Origin not allowed."}, 403
                )(scope, receive, send)
                return
        length_values = [v for k, v in raw_headers if k == b"content-length"]
        if len(length_values) > 1 and len(set(length_values)) > 1:
            await JSONResponse(
                {"code": "invalid_request", "message": "Conflicting Content-Length headers."}, 400
            )(scope, receive, send)
            return
        try:
            declared_length = int(length_values[0]) if length_values else 0
        except ValueError:
            declared_length = MAX_REQUEST_BYTES + 1
        if declared_length > MAX_REQUEST_BYTES or declared_length < 0:
            await JSONResponse(
                {"code": "body_too_large", "message": "Request body is too large."}, 413
            )(scope, receive, send)
            return
        # Read before routing so chunked requests cannot bypass the body cap or
        # make a protocol handler partially mutate state before an overflow.
        body = bytearray()
        try:
            async with asyncio.timeout(BODY_READ_TIMEOUT_SECONDS):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > MAX_REQUEST_BYTES:
                        await JSONResponse(
                            {"code": "body_too_large", "message": "Request body is too large."}, 413
                        )(scope, receive, send)
                        return
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await JSONResponse(
                {"code": "request_timeout", "message": "Timed out reading request body."}, 408
            )(scope, receive, send)
            return
        consumed = False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        async def secured_send(message):
            if message["type"] == "http.response.start":
                existing = list(message.get("headers", []))
                present = {key.lower() for key, _ in existing}
                if b"cache-control" not in present:
                    existing.append((b"cache-control", b"no-store"))
                if b"x-content-type-options" not in present:
                    existing.append((b"x-content-type-options", b"nosniff"))
                message = {**message, "headers": existing}
            await send(message)

        await self.app(scope, replay, secured_send)


def create_app(
    settings: Settings, *, bridge: DotsBridge | None = None, start_worker: bool = True
) -> Starlette:
    """Create a standalone ASGI server, suitable for uvicorn or in-process use.

    The lifespan must run to start durable delivery. Run one uvicorn worker;
    SQLite leases recover an interrupted delivery after at most 30 seconds.
    """
    # OAuth-free MCP remains available for ordinary messaging on a loopback tunnel.
    no_auth = os.environ.get("DOTS_BRIDGE_NO_AUTH") == "1"
    loopback = {"127.0.0.1", "localhost", "::1"}
    if no_auth and (
        settings.host not in loopback or urlsplit(settings.public_base_url).hostname not in loopback
    ):
        raise ValueError("DOTS_BRIDGE_NO_AUTH=1 requires loopback host and public_base_url")
    featherfan = FeatherfanConfig.from_env()
    operate = featherfan.chuanmen is not None or featherfan.zhangluo is not None
    if no_auth and operate:
        raise ValueError("Featherfan tools require OAuth. Unset DOTS_BRIDGE_NO_AUTH.")
    bridge = bridge or DotsBridge(settings)
    auth = None
    if not no_auth:
        auth = PersonalOAuth(
            db_path=settings.db_path,
            public_base_url=settings.public_base_url,
            owner_key=settings.owner_key,
            redirect_uri=settings.redirect_uri,
            client_id=settings.client_id,
            owner_user_id=settings.owner_user_id,
            extra_scopes=(OPERATE_SCOPE,) if operate else (),
        )
        auth.on_revoke = bridge.revoke_subscriptions
    order_watcher = (
        ZhangluoOrderWatcher(
            featherfan.zhangluo,
            bridge,
            interval_seconds=featherfan.order_watch_interval,
            channel=featherfan.order_channel,
        )
        if featherfan.zhangluo is not None
        else None
    )
    mcp = create_mcp(
        bridge, auth, no_auth=no_auth, featherfan=featherfan, order_watcher=order_watcher
    )
    public = urlsplit(settings.public_base_url)
    local_origins = {
        f"http://127.0.0.1:{settings.port}",
        f"http://localhost:{settings.port}",
        f"http://[::1]:{settings.port}",
    }
    allowed_hosts = list({public.hostname, "127.0.0.1", "localhost", "::1"})
    mcp_app = mcp.http_app(
        path="/mcp",
        json_response=True,
        stateless_http=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=[settings.public_base_url, *local_origins],
    )

    def authorize(request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(
            token.encode(), settings.api_key.encode()
        ):
            raise BridgeError(
                "unauthorized", "Invalid or missing application API credentials.", 401
            )

    async def health(request):
        return JSONResponse({"status": "ok"})

    async def subscriptions(request: Request):
        authorize(request)
        return JSONResponse({"subscriptions": await bridge.list_subscriptions()})

    async def submit(request: Request):
        authorize(request)
        payload = await parse_json(request)
        try:
            message = MessageInput.model_validate(payload)
        except ValidationError:
            raise BridgeError(
                "invalid_message", "Invalid message fields; check text, channel and metadata.", 422
            ) from None
        return JSONResponse(await bridge.submit(message), status_code=202)

    async def parse_json(request: Request):
        if (
            request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "application/json"
        ):
            raise BridgeError("invalid_content_type", "Expected application/json.", 415)
        try:
            return json.loads(await request.body(), parse_constant=lambda value: _invalid_json())
        except (ValueError, UnicodeError, RecursionError):
            raise BridgeError("invalid_json", "Expected a valid JSON request body.", 400) from None

    async def get_message(request: Request):
        authorize(request)
        return JSONResponse(await bridge.get_message(request.path_params["request_id"]))

    def query_parameters(request, allowed):
        query = dict(request.query_params)
        if set(query) - allowed or len(query) != len(request.query_params.multi_items()):
            raise BridgeError(
                "invalid_received_query", "Invalid or repeated query parameters.", 422
            )
        return query

    async def response_messages(request: Request):
        authorize(request)
        query = query_parameters(request, {"after", "limit"})
        try:
            validated = ReceivedQuery(
                after=int(query.get("after", 0)), limit=int(query.get("limit", 100))
            )
        except (ValueError, ValidationError):
            raise BridgeError("invalid_received_query", "Invalid after or limit.", 422) from None
        return JSONResponse(
            {
                "messages": await bridge.list_response_messages(
                    request.path_params["request_id"], after=validated.after, limit=validated.limit
                )
            }
        )

    async def received(request: Request):
        authorize(request)
        query = query_parameters(request, {"after", "limit", "channel"})
        try:
            after = int(query.get("after", 0))
            limit = int(query.get("limit", 100))
        except ValueError:
            raise BridgeError(
                "invalid_received_query", "after and limit must be integers.", 422
            ) from None
        return JSONResponse(
            {
                "messages": await bridge.list_received(
                    after=after,
                    limit=limit,
                    channel=query.get("channel"),
                )
            }
        )

    async def consumer_cursor(request: Request):
        authorize(request)
        query = query_parameters(request, {"channel"})
        cursor = await bridge.get_consumer_cursor(
            request.path_params["consumer_id"],
            channel=query.get("channel"),
        )
        return JSONResponse({"cursor": cursor})

    async def acknowledge(request: Request):
        authorize(request)
        payload = await parse_json(request)
        try:
            acknowledgement = ReceivedAcknowledgement.model_validate(payload)
        except ValidationError:
            raise BridgeError(
                "invalid_received_cursor", "Invalid sequence or channel.", 422
            ) from None
        cursor = await bridge.acknowledge_received(
            request.path_params["consumer_id"],
            **acknowledgement.model_dump(),
        )
        return JSONResponse({"cursor": cursor})

    async def delete_subscription(request: Request):
        authorize(request)
        await bridge.initialize()
        await bridge.store.delete_subscription(
            request.path_params["subscription_id"], bridge.owner_user_id
        )
        return JSONResponse({})

    async def bridge_error(request, exc: BridgeError):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            {"code": exc.code, "message": exc.message}, exc.status_code, headers=headers
        )

    @asynccontextmanager
    async def lifespan(app):
        await bridge.initialize()
        async with mcp_app.router.lifespan_context(mcp_app):
            try:
                if start_worker:
                    await bridge.start()
                    if order_watcher is not None:
                        await order_watcher.start()
                yield
            finally:
                if order_watcher is not None:
                    await order_watcher.close()
                await bridge.close()

    app = Starlette(
        routes=[
            Route("/health", health),
            Route("/api/subscriptions", subscriptions),
            Route("/api/subscriptions/{subscription_id}", delete_subscription, methods=["DELETE"]),
            Route("/api/messages", submit, methods=["POST"]),
            Route("/api/messages/{request_id}", get_message),
            Route("/api/messages/{request_id}/responses", response_messages),
            Route("/api/received", received),
            Route("/api/consumers/{consumer_id}", consumer_cursor),
            Route("/api/consumers/{consumer_id}/ack", acknowledge, methods=["POST"]),
            Mount("/", app=mcp_app),
        ],
        lifespan=lifespan,
        exception_handlers={BridgeError: bridge_error},
        middleware=[
            Middleware(
                RequestGuard,
                allowed_origins={settings.public_base_url, *local_origins},
                allowed_hosts=set(allowed_hosts),
            ),
        ],
    )
    app.state.bridge = bridge
    app.state.auth = auth
    app.state.mcp = mcp
    app.state.order_watcher = order_watcher
    return app


def _invalid_json():
    raise ValueError("Non-finite JSON number")
