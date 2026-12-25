"""Operator-configured boundaries for the optional Featherfan tools."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import subprocess
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx
from fastmcp.exceptions import ToolError

from .errors import BridgeError

OPERATE_SCOPE = "featherfan:operate"
PANE_ALIAS = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$"
ORDER_NAME = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
PANE_ACTIONS = {"read", "send", "status"}
CHILD_ENV = {
    "PATH",
    "HOME",
    "LANG",
    "FEATHERFAN_PANES",
    "REX_BIN_PATH",
    "HC_BIN_PATH",
    "HERDR_BIN_PATH",
    "HC_SOCKET",
    "HC_SESSION",
    "HC_TERMINAL_ID",
    "HERDR_SOCKET_PATH",
    "HERDR_PANE_ID",
    "REX_SERVER",
    "REX_RUNTIME_DIR",
    "REX_BLOCK",
    "XDG_RUNTIME_DIR",
    "XDG_STATE_HOME",
    "XDG_CONFIG_HOME",
}
CHUANMEN_TIMEOUT_SECONDS = 80
MAX_CHUANMEN_RESPONSE = 1_048_576
# Order dispatch and collection can each invoke the transport twice.
COORDINATOR_TIMEOUT_SECONDS = 125
MAX_COORDINATOR_RESPONSE = 1_048_576
DEFAULT_ORDER_WATCH_INTERVAL = 10.0
PENDING_ORDER_STATES = frozenset({"dispatching", "dispatched", "dispatch_unknown"})
logger = logging.getLogger(__name__)


def _loopback_origin(value: str) -> str:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        ip = ipaddress.ip_address(host)
        if (
            not ip.is_loopback
            or parsed.scheme != "http"
            or parsed.path not in {"", "/"}
            or parsed.port == 0
            or parsed.username is not None
            or any(c.isspace() or not c.isprintable() or c in "?#%\\" for c in value)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("FEATHERFAN_ZHANGLUO_URL must be a numeric loopback HTTP origin") from None
    host = f"[{ip}]" if ip.version == 6 else str(ip)
    port = f":{parsed.port}" if parsed.port is not None else ""
    return f"http://{host}{port}"


def _error_code(raw: Any) -> str:
    if isinstance(raw, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", raw):
        return f", {raw}"
    return ""


def _project(value: dict[str, Any], fields: str) -> dict[str, Any]:
    return {key: value[key] for key in fields.split() if key in value}


@dataclass(frozen=True)
class Chuanmen:
    executable: str
    access: Mapping[str, frozenset[str]]
    env: Mapping[str, str] = field(repr=False)

    def allows(self, action: str) -> bool:
        return any(action in actions for actions in self.access.values())

    async def call(self, action: str, target: str, *arguments: str) -> dict[str, Any]:
        if action not in self.access.get(target, ()):
            raise ToolError("This Dot is not granted that action on the requested alias.")
        try:
            with anyio.fail_after(CHUANMEN_TIMEOUT_SECONDS):
                async with await anyio.open_process(
                    [self.executable, action, target, *arguments],
                    env=self.env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                ) as process:
                    stdout = bytearray()
                    assert process.stdout is not None
                    async for chunk in process.stdout:
                        stdout.extend(chunk)
                        if len(stdout) > MAX_CHUANMEN_RESPONSE:
                            process.kill()
                            raise ToolError("Chuanmen response is too large.")
                    returncode = await process.wait()
            data = json.loads(stdout)
        except ToolError:
            raise
        except TimeoutError:
            raise ToolError(
                "Chuanmen timed out. Check pane status before repeating a send."
            ) from None
        except (OSError, ValueError, RecursionError):
            raise ToolError("Chuanmen did not return a valid response.") from None
        if not isinstance(data, dict):
            raise ToolError("Chuanmen did not return a valid response.")
        if returncode or data.get("ok") is not True:
            error = data.get("error")
            code = _error_code(error.get("code")) if isinstance(error, dict) else ""
            raise ToolError(f"Chuanmen rejected the action (exit {returncode}{code}).")
        if (
            data.get("target") != target
            or data.get("backend") not in ("rex", "hc", "herdr")
            or not isinstance(data.get("pane_id"), str)
            or not data["pane_id"]
            or (action == "read" and not isinstance(data.get("text"), str))
            or (
                action == "status"
                and (
                    not isinstance(data.get("ready"), bool)
                    or data.get("state")
                    not in ("idle", "done", "working", "blocked", "error", "unknown")
                )
            )
        ):
            raise ToolError("Chuanmen returned an invalid or mismatched destination.")
        extras = {"read": "text", "status": "state ready", "send": ""}
        return _project(data, f"ok target backend pane_id {extras[action]}")


def coordinator_client(origin: str, token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=origin,
        headers={"Authorization": f"Bearer {token}", "x-superbot-actor": "dot"},
        follow_redirects=False,
        trust_env=False,
        timeout=COORDINATOR_TIMEOUT_SECONDS,
    )


@dataclass(frozen=True)
class Zhangluo:
    origin: str
    token: str = field(repr=False)
    targets: frozenset[str]

    def check_target(self, target: Any) -> None:
        if not isinstance(target, str) or target not in self.targets:
            raise ToolError("This Dot is not granted the requested Zhangluo target.")

    async def order(self, order_id: str, action: str | None = None, **body: Any) -> dict[str, Any]:
        try:
            with anyio.fail_after(COORDINATOR_TIMEOUT_SECONDS):
                return await self._order(order_id, action, **body)
        except TimeoutError:
            raise ToolError(
                "Zhangluo is unavailable. Refresh the order before repeating an action."
            ) from None

    async def _order(self, order_id: str, action: str | None = None, **body: Any) -> dict[str, Any]:
        if not re.fullmatch(ORDER_NAME, order_id):
            raise ToolError("Invalid Zhangluo order ID.")
        resource = f"/v1/orders/{order_id}"
        if action == "create":
            self.check_target(body["target"])
            resource = "/v1/orders"
            body = {"id": order_id, **body}
        elif action is not None:
            if action == "handoff":
                self.check_target(body["target"])
            # Check the current target before any transition. The coordinator
            # also checks its grant inside each operation.
            await self._order(order_id)
            resource += f"/{action}"
        try:
            async with coordinator_client(self.origin, self.token) as client:
                async with client.stream(
                    "GET" if action is None else "POST",
                    resource,
                    **({} if action is None else {"json": body}),
                ) as response:
                    status = response.status_code
                    payload = bytearray()
                    async for chunk in response.aiter_bytes():
                        payload.extend(chunk)
                        if len(payload) > MAX_COORDINATOR_RESPONSE:
                            raise ToolError("Zhangluo response is too large.")
        except httpx.HTTPError:
            raise ToolError(
                "Zhangluo is unavailable. Refresh the order before repeating an action."
            ) from None
        try:
            data = json.loads(payload)
        except (ValueError, RecursionError):
            raise ToolError(f"Zhangluo returned an invalid response (HTTP {status}).") from None
        if not 200 <= status < 300:
            error = data.get("error") if isinstance(data, dict) else None
            code = _error_code(error.get("code")) if isinstance(error, dict) else ""
            raise ToolError(f"Zhangluo rejected the action (HTTP {status}{code}).")
        order = data.get("order") if isinstance(data, dict) else None
        if (
            not isinstance(order, dict)
            or order.get("id") != order_id
            or order.get("owner") != "dot"
            or type(order.get("revision")) is not int
            or not isinstance(order.get("state"), str)
        ):
            raise ToolError("Zhangluo returned an invalid or mismatched order.")
        self.check_target(order.get("target"))
        return {"order": _project_order(order)}

    async def list_orders(self, *, pending_only: bool = False) -> list[dict[str, Any]]:
        resource = "/v1/orders?pending=1" if pending_only else "/v1/orders"
        try:
            with anyio.fail_after(COORDINATOR_TIMEOUT_SECONDS):
                async with coordinator_client(self.origin, self.token) as client:
                    async with client.stream("GET", resource) as response:
                        status = response.status_code
                        payload = bytearray()
                        async for chunk in response.aiter_bytes():
                            payload.extend(chunk)
                            if len(payload) > MAX_COORDINATOR_RESPONSE:
                                raise ToolError("Zhangluo response is too large.")
        except (httpx.HTTPError, TimeoutError):
            raise ToolError(
                "Zhangluo is unavailable. Refresh the order before repeating an action."
            ) from None
        try:
            data = json.loads(payload)
        except (ValueError, RecursionError):
            raise ToolError(f"Zhangluo returned an invalid response (HTTP {status}).") from None
        if not 200 <= status < 300:
            error = data.get("error") if isinstance(data, dict) else None
            code = _error_code(error.get("code")) if isinstance(error, dict) else ""
            raise ToolError(f"Zhangluo rejected the action (HTTP {status}{code}).")
        raw_orders = data.get("orders") if isinstance(data, dict) else None
        if not isinstance(raw_orders, list):
            raise ToolError("Zhangluo returned an invalid order list.")
        projected: list[dict[str, Any]] = []
        for order in raw_orders:
            if (
                not isinstance(order, dict)
                or not isinstance(order.get("id"), str)
                or not re.fullmatch(ORDER_NAME, order["id"])
                or order.get("owner") != "dot"
                or type(order.get("revision")) is not int
                or not isinstance(order.get("state"), str)
                or order.get("target") not in self.targets
            ):
                continue
            projected.append(_project_order(order))
        return projected


def _project_order(order: dict[str, Any]) -> dict[str, Any]:
    public = _project(order, "id target brief revision state plan")
    for key, fields in (
        ("assignment", "id orderId target revision phase backend pane_id at"),
        ("result", "assignmentId orderId target revision phase backend pane_id text at"),
        ("observation", "state ready at detail"),
    ):
        if isinstance(value := order.get(key), dict):
            public[key] = _project(value, fields)
    history = order.get("history")
    if isinstance(history, list):
        public["history"] = [
            _project(item, "event at revision detail")
            for item in history
            if isinstance(item, dict)
        ]
    return public


def _order_event_key(order: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """Return (kind, dedupe_key, assignment_id, summary_text) when a Dot wakeup is due."""
    order_id = order.get("id")
    target = order.get("target")
    revision = order.get("revision")
    state = order.get("state")
    if (
        not isinstance(order_id, str)
        or not isinstance(target, str)
        or type(revision) is not int
        or not isinstance(state, str)
    ):
        return None
    if state == "planned":
        plan = order.get("plan")
        history = order.get("history")
        has_proposal = isinstance(history, list) and any(
            isinstance(item, dict)
            and item.get("event") == "proposal_received"
            and item.get("revision") == revision
            for item in history
        )
        if not has_proposal or not isinstance(plan, str) or not plan.strip():
            return None
        assignment_id = f"rev-{revision}"
        digest = hashlib.sha256(f"proposal\0{order_id}\0{revision}".encode()).hexdigest()[:32]
        text = (
            f"Zhangluo proposal ready for order {order_id} "
            f"(target={target}, revision={revision}).\n\n{plan}"
        )
        return "order_proposal", f"zhangluo-proposal-{digest}", assignment_id, text
    if state == "review":
        result = order.get("result")
        if not isinstance(result, dict):
            return None
        result_text = result.get("text")
        assignment_id = result.get("assignmentId")
        if (
            not isinstance(result_text, str)
            or not result_text.strip()
            or not isinstance(assignment_id, str)
            or not assignment_id
        ):
            return None
        digest = hashlib.sha256(
            f"result\0{order_id}\0{revision}\0{assignment_id}".encode()
        ).hexdigest()[:32]
        text = (
            f"Zhangluo execution result ready for review on order {order_id} "
            f"(target={target}, revision={revision}, assignment={assignment_id}).\n\n"
            f"{result_text}"
        )
        return "order_result", f"zhangluo-result-{digest}", assignment_id, text
    if state in PENDING_ORDER_STATES:
        observation = order.get("observation")
        assignment = order.get("assignment")
        if (
            isinstance(observation, dict)
            and observation.get("state") == "blocked"
            and isinstance(assignment, dict)
            and isinstance(assignment.get("id"), str)
            and assignment["id"]
        ):
            assignment_id = assignment["id"]
            detail = observation.get("detail")
            detail_text = (
                detail
                if isinstance(detail, str) and detail.strip()
                else "Worker pane is blocked (check approval dialog or input state)."
            )
            digest = hashlib.sha256(
                f"blocked\0{order_id}\0{revision}\0{assignment_id}".encode()
            ).hexdigest()[:32]
            text = (
                f"Zhangluo order {order_id} is blocked "
                f"(target={target}, revision={revision}, assignment={assignment_id}): "
                f"{detail_text}"
            )
            return "order_blocked", f"zhangluo-blocked-{digest}", assignment_id, text
    return None


class ZhangluoOrderWatcher:
    """Proactively watch Dot-owned Zhangluo orders and wake the Dot via MCP Events."""

    def __init__(
        self,
        zhangluo: Zhangluo,
        bridge: Any,
        *,
        interval_seconds: float = DEFAULT_ORDER_WATCH_INTERVAL,
        channel: str | None = None,
    ):
        self.zhangluo = zhangluo
        self.bridge = bridge
        self.interval_seconds = max(1.0, interval_seconds)
        self.channel = channel
        self._seen: set[str] = set()
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def mark_seen(self, order: dict[str, Any]) -> None:
        event = _order_event_key(order)
        if event is not None:
            self._seen.add(event[1])

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="dots-bridge-order-watcher")

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _select_subscription(self) -> dict[str, Any] | None:
        subscriptions = await self.bridge.list_subscriptions()
        if not subscriptions:
            return None
        if self.channel:
            matching = [sub for sub in subscriptions if sub.get("channel") == self.channel]
            return matching[0] if len(matching) == 1 else None
        if len(subscriptions) == 1:
            return subscriptions[0]
        defaults = [sub for sub in subscriptions if sub.get("channel") == "default"]
        return defaults[0] if len(defaults) == 1 else None

    async def poll_once(self) -> int:
        sub = await self._select_subscription()
        if sub is None:
            return 0
        orders = await self.zhangluo.list_orders()
        emitted = 0
        for order in orders:
            if order.get("state") in PENDING_ORDER_STATES:
                try:
                    order = (await self.zhangluo.order(order["id"], "result"))["order"]
                except ToolError:
                    continue
            event = _order_event_key(order)
            if event is None:
                continue
            kind, dedupe_key, assignment_id, text = event
            if dedupe_key in self._seen:
                continue
            try:
                await self.bridge.send_message(
                    text[:16000],
                    channel=sub["channel"],
                    subscription_id=sub["id"],
                    metadata={
                        "source": "zhangluo",
                        "kind": kind,
                        "featherfan_order_id": order["id"],
                        "revision": order["revision"],
                        "state": order["state"],
                        "target": order["target"],
                        "assignment_id": assignment_id,
                        "truncated": len(text) > 16000,
                    },
                    idempotency_key=dedupe_key,
                )
            except BridgeError as exc:
                if exc.code == "idempotency_conflict":
                    self._seen.add(dedupe_key)
                else:
                    logger.warning("order_watch_notify_failed code=%s", exc.code)
                continue
            self._seen.add(dedupe_key)
            emitted += 1
        return emitted

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except (ToolError, BridgeError, OSError):
                logger.debug("order_watch_poll_skipped", exc_info=True)
            except Exception as exc:
                logger.warning("Unexpected order watcher error: %s", type(exc).__name__)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval_seconds)
            except TimeoutError:
                pass


@dataclass(frozen=True)
class FeatherfanConfig:
    chuanmen: Chuanmen | None
    zhangluo: Zhangluo | None
    order_watch_interval: float = DEFAULT_ORDER_WATCH_INTERVAL
    order_channel: str | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> FeatherfanConfig:
        env = os.environ if environ is None else environ
        binary = env.get("FEATHERFAN_CHUANMEN_BIN")
        access = env.get("FEATHERFAN_CHUANMEN_ACCESS")
        chuanmen = None
        if binary is not None or access is not None:
            if not binary or not Path(binary).is_absolute() or not access:
                raise ValueError(
                    "Set FEATHERFAN_CHUANMEN_BIN to an absolute path and provide "
                    "FEATHERFAN_CHUANMEN_ACCESS"
                )
            try:
                grants = json.loads(access)
            except (ValueError, RecursionError):
                raise ValueError(
                    "FEATHERFAN_CHUANMEN_ACCESS must be a JSON alias/action map"
                ) from None
            if (
                not isinstance(grants, dict)
                or not grants
                or any(
                    not re.fullmatch(PANE_ALIAS, alias)
                    or not isinstance(actions, list)
                    or not actions
                    or any(
                        not isinstance(action, str) or action not in PANE_ACTIONS
                        for action in actions
                    )
                    for alias, actions in grants.items()
                )
            ):
                raise ValueError(
                    "FEATHERFAN_CHUANMEN_ACCESS must map aliases to read, send or status"
                )
            pane_config = env.get("FEATHERFAN_PANES")
            if not pane_config or not Path(pane_config).is_absolute():
                raise ValueError("FEATHERFAN_PANES must be an explicit absolute alias config path")
            chuanmen = Chuanmen(
                binary,
                {alias: frozenset(actions) for alias, actions in grants.items()},
                {
                    key: value
                    for key, value in env.items()
                    if key in CHILD_ENV or key.startswith("LC_")
                },
            )
        zhangluo = None
        target_config = env.get("FEATHERFAN_ZHANGLUO_TARGETS")
        origin = env.get("FEATHERFAN_ZHANGLUO_URL")
        if origin is not None or target_config is not None:
            targets = frozenset(alias.strip() for alias in (target_config or "").split(","))
            token = env.get("FEATHERFAN_BRIDGE_TOKEN", "")
            if (
                not origin
                or any(not re.fullmatch(ORDER_NAME, alias) for alias in targets)
                or not token
                or any(not 33 <= ord(c) <= 126 for c in token)
            ):
                raise ValueError(
                    "Set FEATHERFAN_ZHANGLUO_URL, FEATHERFAN_ZHANGLUO_TARGETS and "
                    "FEATHERFAN_BRIDGE_TOKEN together"
                )
            zhangluo = Zhangluo(_loopback_origin(origin), token, targets)
        raw_interval = env.get("FEATHERFAN_ORDER_WATCH_INTERVAL")
        watch_interval = DEFAULT_ORDER_WATCH_INTERVAL
        if raw_interval:
            try:
                parsed_interval = float(raw_interval)
                if parsed_interval >= 1.0:
                    watch_interval = parsed_interval
            except ValueError:
                pass
        raw_channel = env.get("FEATHERFAN_ORDER_CHANNEL")
        order_channel = raw_channel.strip() if raw_channel and raw_channel.strip() else None
        return cls(chuanmen, zhangluo, watch_interval, order_channel)
