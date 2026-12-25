"""Exercise opt-in tools and message correlation through the actual authenticated MCP app."""

from __future__ import annotations

import json
import sys
from contextlib import asynccontextmanager

import httpx
import pytest
from cryptography.fernet import Fernet
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from test_app import API_KEY, WEBHOOK_SECRET, bearer, login, rpc, running_app, subscribe

from dots_bridge import Settings, create_app
from dots_bridge.featherfan import OPERATE_SCOPE, FeatherfanConfig, coordinator_client

ORDER_TOKEN = "isolated-zhangluo-test-token"
SCOPES = f"events:read messages:reply {OPERATE_SCOPE}"


async def tool(client, token, name, **arguments):
    response = await rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["result"]


async def tools(client, token):
    response = await rpc(client, token, "tools/list")
    assert response.status_code == 200, response.text
    return {tool["name"]: tool for tool in response.json()["result"]["tools"]}


def pane_config(monkeypatch, tmp_path):
    pane_file = tmp_path / "panes.json"
    pane_file.write_text(json.dumps({"targets": {"writer": {}, "reviewer": {}}}))
    runner = tmp_path / "isolated-chuanmen"
    argv_log = tmp_path / "argv.jsonl"
    runner.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "assert 'FEATHERFAN_BRIDGE_TOKEN' not in os.environ\n"
        "assert os.environ['HC_SOCKET'] == '/isolated/hc.sock'\n"
        "assert os.environ['HERDR_SOCKET_PATH'] == '/isolated/herdr.sock'\n"
        "assert os.environ['REX_SERVER'] == 'fixture-rex'\n"
        "assert os.environ['REX_BLOCK'] == 'block:caller-rex'\n"
        "assert os.environ['HERDR_PANE_ID'] == 'w1:pA'\n"
        "assert os.environ['HC_TERMINAL_ID'] == 'term-caller-hc'\n"
        f"assert os.environ['FEATHERFAN_PANES'] == {str(pane_file)!r}\n"
        f"with Path({str(argv_log)!r}).open('a') as log:\n"
        "    print(json.dumps(sys.argv[1:]), file=log)\n"
        "action, target = sys.argv[1:3]\n"
        "result = {'ok': True, 'target': target, 'backend': 'rex',\n"
        "          'pane_id': 'block:fixture', 'state': 'done',\n"
        "          'ready': True, 'text': 'Pane text'}\n"
        "print(json.dumps(result))\n"
    )
    runner.chmod(0o700)
    monkeypatch.setenv("FEATHERFAN_CHUANMEN_BIN", str(runner))
    monkeypatch.setenv("FEATHERFAN_PANES", str(pane_file))
    monkeypatch.setenv("HC_SOCKET", "/isolated/hc.sock")
    monkeypatch.setenv("HERDR_SOCKET_PATH", "/isolated/herdr.sock")
    monkeypatch.setenv("REX_SERVER", "fixture-rex")
    monkeypatch.setenv("REX_BLOCK", "block:caller-rex")
    monkeypatch.setenv("HERDR_PANE_ID", "w1:pA")
    monkeypatch.setenv("HC_TERMINAL_ID", "term-caller-hc")
    monkeypatch.setenv(
        "FEATHERFAN_CHUANMEN_ACCESS", '{"writer":["send","status"],"reviewer":["read"]}'
    )
    return argv_log


def coordinator(monkeypatch):
    monkeypatch.setenv("FEATHERFAN_ZHANGLUO_URL", "http://127.0.0.1:9843")
    monkeypatch.setenv("FEATHERFAN_ZHANGLUO_TARGETS", "writer,reviewer")
    monkeypatch.setenv("FEATHERFAN_BRIDGE_TOKEN", ORDER_TOKEN)
    calls = []
    order = {"id": "memo", "owner": "dot", "target": "writer", "revision": 0, "state": "draft"}

    async def orders(request: Request):
        assert request.headers["authorization"] == f"Bearer {ORDER_TOKEN}"
        assert request.headers["x-superbot-actor"] == "dot"
        assert request.url.netloc == "127.0.0.1:9843"
        body = await request.json() if request.method == "POST" else None
        assert body is None or not ({"actor", "owner"} & body.keys())
        calls.append((request.method, request.url.path, body))
        action = request.path_params.get("action")
        if "id" not in request.path_params:
            if request.method == "GET":
                return JSONResponse({"orders": [order]})
            order.update(body)
        elif action == "plan":
            order.update(plan=body["plan"], state="planned", revision=body["revision"] + 1)
        elif action in ("propose", "approve"):
            order.update(
                state="dispatched",
                assignment={
                    "id": "fixture-turn",
                    "owner": "dot",
                    "phase": "plan" if action == "propose" else "execute",
                },
            )
        elif action == "result" and order["assignment"]["phase"] == "plan":
            next_rev = order["revision"] + 1
            order.update(
                state="planned",
                plan="Agent plan",
                revision=next_rev,
                history=[{"event": "proposal_received", "revision": next_rev}],
            )
        elif action == "result":
            order.update(
                state="review",
                result={"assignmentId": "fixture-turn", "owner": "dot", "text": "Finished."},
            )
        elif action == "accept":
            order.update(state="completed")
        elif action == "handoff":
            order.update(state="draft", target=body["target"], revision=body["revision"] + 1)
        elif action == "note":
            order.update(history=[{"event": "note", "actor": "dot", "detail": body["note"]}])
        return JSONResponse({"order": order})

    app = Starlette(
        routes=[
            Route("/v1/orders", orders, methods=["GET", "POST"]),
            Route("/v1/orders/{id}", orders),
            Route("/v1/orders/{id}/{action}", orders, methods=["POST"]),
        ]
    )

    @asynccontextmanager
    async def embedded(origin, token):
        async with coordinator_client(origin, token) as client:
            assert not client.follow_redirects and not client.trust_env
            async with httpx.AsyncClient(
                base_url=client.base_url,
                headers=client.headers,
                transport=httpx.ASGITransport(app=app),
            ) as embedded_client:
                yield embedded_client

    monkeypatch.setattr("dots_bridge.featherfan.coordinator_client", embedded)
    return calls


async def test_featherfan_tools_are_hidden_until_explicitly_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("DOTS_BRIDGE_HERDR_TOOLS", "1")
    async with running_app(tmp_path) as (client, _, _, _):
        token = (await login(client))["access_token"]
        assert not any(
            name.startswith(("gbb_", "chuanmen_", "zhangluo_"))
            for name in await tools(client, token)
        )
        assert (await client.post("/herdr/webhook")).status_code == 404


async def test_chuanmen_requires_oauth_scope_and_per_alias_permission(tmp_path, monkeypatch):
    log = pane_config(monkeypatch, tmp_path)
    monkeypatch.setenv("FEATHERFAN_BRIDGE_TOKEN", ORDER_TOKEN)
    async with running_app(tmp_path) as (client, _, _, _):
        base_token = (await login(client))["access_token"]
        assert "chuanmen_send" not in await tools(client, base_token)
        assert (await tool(client, base_token, "chuanmen_send", target="writer", text="x"))[
            "isError"
        ]
        token = (await login(client, scope=SCOPES))["access_token"]
        available = await tools(client, token)
        assert {name for name in available if name.startswith("chuanmen_")} == {
            "chuanmen_read",
            "chuanmen_send",
            "chuanmen_status",
        }
        assert available["chuanmen_status"]["securitySchemes"] == [
            {"type": "oauth2", "scopes": [OPERATE_SCOPE]}
        ]
        assert set(available["chuanmen_send"]["inputSchema"]["properties"]) == {"target", "text"}
        rejected = [
            ("chuanmen_read", {"target": "writer"}),
            ("chuanmen_read", {"target": "/tmp/pane"}),
            ("chuanmen_send", {"target": "reviewer", "text": "hello"}),
            ("chuanmen_status", {"target": "unknown"}),
        ]
        for name, args in rejected:
            assert (await tool(client, token, name, **args))["isError"]
        assert not log.exists()
        assert not any(name.startswith("zhangluo_") for name in available)
        literal = '--flag; $(echo "never executed") 继续'
        sent = await tool(client, token, "chuanmen_send", target="writer", text=literal)
        assert sent["structuredContent"] == {
            "ok": True,
            "target": "writer",
            "backend": "rex",
            "pane_id": "block:fixture",
        }
        read = await tool(client, token, "chuanmen_read", target="reviewer", lines=22)
        assert read["structuredContent"]["text"] == "Pane text"
        status = await tool(client, token, "chuanmen_status", target="writer")
        assert status["structuredContent"]["ready"] is True
        assert "text" not in status["structuredContent"]
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        ["send", "writer", literal],
        ["read", "reviewer", "--lines", "22"],
        ["status", "writer"],
    ]


async def test_chuanmen_send_counts_unicode_code_points(tmp_path, monkeypatch):
    log = pane_config(monkeypatch, tmp_path)
    maximum = "📝" * 8_192
    async with running_app(tmp_path) as (client, _, _, _):
        token = (await login(client, scope=SCOPES))["access_token"]
        available = await tools(client, token)
        schema = available["chuanmen_send"]["inputSchema"]["properties"]["text"]
        assert schema["maxLength"] == 8_192
        accepted = await tool(client, token, "chuanmen_send", target="writer", text=maximum)
        assert not accepted.get("isError")
        denied = await tool(client, token, "chuanmen_send", target="writer", text=maximum + "x")
        assert denied["isError"]
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        ["send", "writer", maximum]
    ]


@pytest.mark.parametrize(
    ("name", "field", "limit", "arguments", "endpoint"),
    [
        ("zhangluo_order", "brief", 2_000, {"target": "writer"}, "/v1/orders"),
        ("zhangluo_plan", "plan", 4_000, {"revision": 0}, "/v1/orders/memo/plan"),
    ],
)
async def test_zhangluo_text_uses_utf16_code_units(
    tmp_path, monkeypatch, name, field, limit, arguments, endpoint
):
    calls = coordinator(monkeypatch)
    maximum = "📝" * (limit // 2)
    async with running_app(tmp_path) as (client, _, _, _):
        token = (await login(client, scope=SCOPES))["access_token"]
        available = await tools(client, token)
        schema = available[name]["inputSchema"]["properties"][field]
        assert schema["maxLength"] == limit
        assert "UTF-16 code units" in schema["description"]
        denied = await tool(client, token, name, id="memo", **arguments, **{field: maximum + "x"})
        assert denied["isError"]
        assert not calls
        accepted = await tool(client, token, name, id="memo", **arguments, **{field: maximum})
        assert not accepted.get("isError")
    method, path, body = calls[-1]
    assert (method, path, body[field]) == ("POST", endpoint, maximum)


async def test_chuanmen_read_only_grant_hides_send_and_status(tmp_path, monkeypatch):
    pane_config(monkeypatch, tmp_path)
    monkeypatch.setenv("FEATHERFAN_CHUANMEN_ACCESS", '{"reviewer":["read"]}')
    async with running_app(tmp_path) as (client, _, _, _):
        token = (await login(client, scope=SCOPES))["access_token"]
        assert {name for name in await tools(client, token) if name.startswith("chuanmen_")} == {
            "chuanmen_read"
        }


async def test_zhangluo_runs_revisioned_flow_and_returns_result_to_caller(tmp_path, monkeypatch):
    calls = coordinator(monkeypatch)
    async with running_app(tmp_path) as (client, _, _, _):
        token = (await login(client, scope=SCOPES))["access_token"]
        available = await tools(client, token)
        assert not any(name.startswith("chuanmen_") for name in available)
        assert set(available["zhangluo_order"]["inputSchema"]["properties"]) == {
            "id",
            "target",
            "brief",
        }

        async def order(name, **kwargs):
            result = await tool(client, token, "zhangluo_" + name, id="memo", **kwargs)
            assert not result.get("isError"), result
            structured = result["structuredContent"]["order"]
            encoded = json.dumps(structured)
            assert '"owner"' not in encoded and '"actor"' not in encoded
            return structured

        for name, args in [
            ("order", {"id": "memo", "target": "unknown", "brief": "write"}),
            ("refresh", {"id": "memo/../other"}),
            ("handoff", {"id": "memo", "target": "unknown", "revision": 1, "reason": "x"}),
        ]:
            assert (await tool(client, token, f"zhangluo_{name}", **args))["isError"]
        assert not calls
        assert (await order("order", target="writer", brief="Write a memo"))["state"] == "draft"
        assert (await order("handoff", target="reviewer", revision=0, reason="Review"))[
            "target"
        ] == "reviewer"
        assert (await order("plan", revision=1, plan="Draft a memo"))["revision"] == 2
        assert (await order("propose", revision=2))["assignment"]["phase"] == "plan"
        assert (await order("result"))["plan"] == "Agent plan"
        assert (await order("note", note="Include examples"))["history"][0]["event"] == "note"
        assert (await order("approve", revision=3))["assignment"]["phase"] == "execute"
        assert (await order("result"))["result"]["text"] == "Finished."
        assert (await order("refresh"))["state"] == "review"
        assert (await order("accept", revision=3))["state"] == "completed"
    assert [call for call in calls if call[0] == "POST"] == [
        ("POST", "/v1/orders", {"id": "memo", "target": "writer", "brief": "Write a memo"}),
        (
            "POST",
            "/v1/orders/memo/handoff",
            {"target": "reviewer", "revision": 0, "reason": "Review"},
        ),
        ("POST", "/v1/orders/memo/plan", {"revision": 1, "plan": "Draft a memo"}),
        ("POST", "/v1/orders/memo/propose", {"revision": 2}),
        ("POST", "/v1/orders/memo/result", {}),
        ("POST", "/v1/orders/memo/note", {"note": "Include examples"}),
        ("POST", "/v1/orders/memo/approve", {"revision": 3}),
        ("POST", "/v1/orders/memo/result", {}),
        ("POST", "/v1/orders/memo/accept", {"revision": 3}),
    ]
    assert len([call for call in calls if call[0] == "GET"]) == 9


async def test_origin_subscription_gets_notification_and_bot_gets_progress_and_reply(
    tmp_path, monkeypatch
):
    coordinator(monkeypatch)
    async with running_app(tmp_path) as (client, _, bridge, webhook):
        token = (await login(client, scope=SCOPES))["access_token"]
        destinations = []

        async def capture(url, body, headers):
            destinations.append(url)
            return await webhook("https://hooks.example/ingress", body, headers)

        bridge.webhook_post = capture
        original_sub = await subscribe(client, token)
        other_sub = await rpc(
            client,
            token,
            "events/subscribe",
            {
                "name": "app.message.created",
                "arguments": {"channel": "chat"},
                "delivery": {
                    "mode": "webhook",
                    "url": "https://hooks.example/other",
                    "secret": WEBHOOK_SECRET,
                },
            },
        )
        assert other_sub.json()["result"]["id"] != original_sub
        submitted = await client.post(
            "/api/messages",
            headers=bearer(API_KEY),
            json={
                "text": "Make a memo",
                "channel": "chat",
                "subscription_id": original_sub,
                "metadata": {"featherfan_order_id": "memo"},
            },
        )
        assert submitted.status_code == 202
        request_id = submitted.json()["request_id"]
        assert await bridge.process_next()
        assert not (
            await tool(
                client,
                token,
                "report_progress",
                request_id=request_id,
                text="Writing",
                idempotency_key="progress-once",
            )
        ).get("isError")
        for name, args in [
            ("order", {"target": "writer", "brief": "Write"}),
            ("plan", {"revision": 0, "plan": "First draft"}),
            ("approve", {"revision": 1}),
            ("result", {}),
        ]:
            assert not (await tool(client, token, f"zhangluo_{name}", id="memo", **args)).get(
                "isError"
            )
        assert (
            await tool(client, token, "zhangluo_notify_result", id="other", request_id=request_id)
        )["isError"]
        notification = (
            await tool(client, token, "zhangluo_notify_result", id="memo", request_id=request_id)
        )["structuredContent"]
        assert notification["delivery_status"] == "queued"
        generated_origin = await tool(
            client,
            token,
            "zhangluo_notify_result",
            id="memo",
            request_id=notification["request_id"],
        )
        assert generated_origin["isError"]
        assert (
            await tool(client, token, "zhangluo_notify_result", id="memo", request_id=request_id)
        )["structuredContent"]["request_id"] == notification["request_id"]
        assert await bridge.process_next()
        assert not await bridge.process_next()
        assert destinations == [
            "https://hooks.example/ingress",
            "https://hooks.example/other",
            "https://hooks.example/ingress",
            "https://hooks.example/ingress",
        ]
        event = webhook.events[-1][0]["data"]
        assert event["text"] == "Zhangluo result for memo\n\nFinished."
        assert event["metadata"]["origin_request_id"] == request_id
        assert not (
            await tool(client, token, "reply_to_app", request_id=request_id, text="Finished.")
        ).get("isError")
        inbox = (await client.get("/api/received", headers=bearer(API_KEY))).json()["messages"]
        assert [(item["request_id"], item["kind"], item["text"]) for item in inbox] == [
            (request_id, "progress", "Writing"),
            (request_id, "reply", "Finished."),
        ]


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:1",
        "https://127.0.0.1",
        "http://192.0.2.1",
        "http://127.0.0.1/other",
        "http://127.0.0.1?x",
    ],
)
def test_coordinator_requires_a_numeric_loopback_origin(origin):
    with pytest.raises(ValueError, match="numeric loopback HTTP origin"):
        FeatherfanConfig.from_env(
            {
                "FEATHERFAN_ZHANGLUO_URL": origin,
                "FEATHERFAN_ZHANGLUO_TARGETS": "writer",
                "FEATHERFAN_BRIDGE_TOKEN": ORDER_TOKEN,
            }
        )


async def test_no_auth_mode_refuses_pane_tools(tmp_path, monkeypatch):
    pane_config(monkeypatch, tmp_path)
    monkeypatch.setenv("DOTS_BRIDGE_NO_AUTH", "1")
    db_path = tmp_path / "unopened.sqlite3"
    settings = Settings(
        owner_key="a" * 32,
        api_key="b" * 32,
        storage_key=Fernet.generate_key().decode(),
        db_path=db_path,
    )
    with pytest.raises(ValueError, match="require OAuth"):
        create_app(settings)
    assert not db_path.exists()


async def test_loopback_tunnel_messaging_remains_usable_without_oauth(tmp_path, monkeypatch):
    monkeypatch.setenv("DOTS_BRIDGE_NO_AUTH", "1")
    settings = Settings(
        owner_key="a" * 32,
        api_key=API_KEY,
        storage_key=Fernet.generate_key().decode(),
        db_path=tmp_path / "tunnel.sqlite3",
    )
    app = create_app(settings, start_worker=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=settings.public_base_url,
        ) as client:
            available = await tools(client, "")
            assert available["send_to_app"]["securitySchemes"] == [{"type": "noauth"}]
            assert app.state.auth is None
            assert (await client.get("/api/received")).status_code == 401
            await tool(
                client, "", "send_to_app", text="Tunnel hello", idempotency_key="tunnel-hello"
            )
            inbox = (await client.get("/api/received", headers=bearer(API_KEY))).json()
            assert inbox["messages"][0]["text"] == "Tunnel hello"


async def test_notification_requires_event_and_message_scopes(tmp_path, monkeypatch):
    calls = coordinator(monkeypatch)
    async with running_app(tmp_path) as (client, _, _, _):
        for scope in (
            OPERATE_SCOPE,
            f"{OPERATE_SCOPE} events:read",
            f"{OPERATE_SCOPE} messages:reply",
        ):
            token = (await login(client, scope=scope))["access_token"]
            available = await tools(client, token)
            assert "zhangluo_result" in available
            assert "zhangluo_notify_result" not in available
            denied = await tool(
                client,
                token,
                "zhangluo_notify_result",
                id="memo",
                request_id="req_" + "a" * 32,
            )
            assert denied["isError"]
        token = (await login(client, scope=SCOPES))["access_token"]
        available = await tools(client, token)
        scheme = available["zhangluo_notify_result"]["securitySchemes"]
        assert scheme == [
            {"type": "oauth2", "scopes": [OPERATE_SCOPE, "events:read", "messages:reply"]}
        ]
    assert calls == []


async def test_existing_orders_require_current_grant_before_read_or_action(tmp_path, monkeypatch):
    calls = coordinator(monkeypatch)
    monkeypatch.setenv("FEATHERFAN_ZHANGLUO_TARGETS", "reviewer")
    async with running_app(tmp_path) as (client, _, _, _):
        token = (await login(client, scope=SCOPES))["access_token"]
        for name, args in (
            ("refresh", {}),
            ("approve", {"revision": 0}),
            ("result", {}),
            ("handoff", {"target": "reviewer", "revision": 0, "reason": "Move to reviewer"}),
        ):
            denied = await tool(client, token, f"zhangluo_{name}", id="memo", **args)
            assert denied["isError"]
            assert "'writer'" not in str(denied)
    assert calls == [("GET", "/v1/orders/memo", None)] * 4


async def test_order_watcher_wakes_subscribed_dot_on_proposal_and_result(tmp_path, monkeypatch):
    coordinator(monkeypatch)
    async with running_app(tmp_path) as (client, app, bridge, webhook):
        token = (await login(client, scope=SCOPES))["access_token"]
        await subscribe(client, token)
        watcher = app.state.order_watcher
        assert watcher is not None

        # Create and propose a plan without calling zhangluo_result synchronously.
        assert not (
            await tool(
                client, token, "zhangluo_order", id="memo", target="writer", brief="Write memo"
            )
        ).get("isError")
        assert not (await tool(client, token, "zhangluo_propose", id="memo", revision=0)).get(
            "isError"
        )

        # Listing tool exposes the Dot's order.
        listed = await tool(client, token, "zhangluo_orders", pending_only=True)
        assert not listed.get("isError")
        assert [item["id"] for item in listed["structuredContent"]["orders"]] == ["memo"]

        # Background watcher polls, collects the proposal, and wakes the Dot once.
        assert await watcher.poll_once() == 1
        assert await watcher.poll_once() == 0
        assert await bridge.process_next()
        proposal_event = webhook.events[-1][0]["data"]
        assert proposal_event["metadata"]["source"] == "zhangluo"
        assert proposal_event["metadata"]["kind"] == "order_proposal"
        assert proposal_event["metadata"]["featherfan_order_id"] == "memo"
        assert proposal_event["metadata"]["revision"] == 1
        assert "Agent plan" in proposal_event["text"]

        # Approve execution -> background watcher collects review result and wakes the Dot once.
        assert not (await tool(client, token, "zhangluo_approve", id="memo", revision=1)).get(
            "isError"
        )
        assert await watcher.poll_once() == 1
        assert await watcher.poll_once() == 0
        assert await bridge.process_next()
        result_event = webhook.events[-1][0]["data"]
        assert result_event["metadata"]["source"] == "zhangluo"
        assert result_event["metadata"]["kind"] == "order_result"
        assert result_event["metadata"]["assignment_id"] == "fixture-turn"
        assert "Finished." in result_event["text"]
