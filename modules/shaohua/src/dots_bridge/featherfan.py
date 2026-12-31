"""Operator-configured boundaries for the optional Featherfan tools."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx
from fastmcp.exceptions import ToolError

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
        return {"order": public}


@dataclass(frozen=True)
class FeatherfanConfig:
    chuanmen: Chuanmen | None
    zhangluo: Zhangluo | None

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
        return cls(chuanmen, zhangluo)
