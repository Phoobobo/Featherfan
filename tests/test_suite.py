"""Run the three real modules together with one deterministic terminal fixture."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "modules/shaohua/tests"))
from test_app import API_KEY, bearer, login, rpc, running_app, subscribe


@pytest.mark.asyncio
async def test_bot_order_to_dot_result(tmp_path, monkeypatch):
    binary = tmp_path / "hc"
    shutil.copyfile(ROOT / "tests/fixtures/hc.py", binary)
    binary.chmod(0o700)
    panes = tmp_path / "panes.json"
    panes.write_text(json.dumps({"targets": {"writer": {"backend": "hc", "pane": "t1", "agent": "codex"}}}))
    panes.chmod(0o600)
    config = {
        "HC_BIN_PATH": str(binary),
        "FEATHERFAN_PANES": str(panes),
        "FEATHERFAN_ORDER_TARGETS": "writer",
        "FEATHERFAN_ZHANGLUO_TARGETS": "writer",
        "FEATHERFAN_CHUANMEN_BIN": str(ROOT / "bin/chuanmen"),
        "FEATHERFAN_CHUANMEN_ACCESS": '{"writer":["status"]}',
        "FEATHERFAN_BRIDGE_TOKEN": "suite-test-bridge-only",
        "SUPERBOT_TOKEN": "suite-test-operator-only",
        "SUPERBOT_STATE": str(tmp_path / "orders"),
    }
    for key, value in config.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HC_SOCKET", raising=False)
    with subprocess.Popen(
        [str(ROOT / "bin/featherfan"), "zhangluo", "serve", "--port", "0", "--live"],
        stdout=subprocess.PIPE, text=True,
    ) as service:
        try:
            url = json.loads(service.stdout.readline())["url"]
            monkeypatch.setenv("FEATHERFAN_ZHANGLUO_URL", url)
            async with running_app(tmp_path) as (client, _, bridge, webhook):
                token = (await login(client, scope="events:read messages:reply featherfan:operate"))["access_token"]

                async def call(name, **arguments):
                    response = await rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
                    result = response.json()["result"]
                    assert response.is_success and not result.get("isError"), result
                    return result.get("structuredContent", {})

                sub = await subscribe(client, token)
                message = await client.post("/api/messages", headers=bearer(API_KEY), json={
                    "text": "Compare both revisions", "channel": "chat", "subscription_id": sub,
                    "metadata": {"featherfan_order_id": "revision-check"},
                })
                assert message.status_code == 202
                request = message.json()["request_id"]
                assert await bridge.process_next()
                assert webhook.events[-1][0]["data"]["text"] == "Compare both revisions"
                status = await call("chuanmen_status", target="writer")
                assert status["backend"] == "hc" and status["ready"]

                async def order(action, **kwargs):
                    return (await call("zhangluo_" + action, id="revision-check", **kwargs))["order"]

                assert (await order("order", target="writer", brief="Compare both revisions"))["state"] == "draft"
                assert (await order("propose", revision=0))["assignment"]["phase"] == "plan"
                plan = await order("result")
                assert (plan["revision"], plan["plan"]) == (1, "Compare the two revision numbers.")
                run = await order("approve", revision=1)
                assert run["assignment"]["pane_id"] == "t1"
                result = (await order("result"))["result"]
                assert result["assignmentId"] == run["assignment"]["id"]
                assert result["text"] == "Checked head 7 and base 6."
                assert (await order("accept", revision=1))["state"] == "completed"
                await call("zhangluo_notify_result", id="revision-check", request_id=request)
                assert await bridge.process_next()
                assert webhook.events[-1][0]["data"]["metadata"]["origin_request_id"] == request
                await call("reply_to_app", request_id=request, text=result["text"])
                inbox = (await client.get("/api/received", headers=bearer(API_KEY))).json()["messages"]
                assert [(row["request_id"], row["kind"], row["text"]) for row in inbox] == [
                    (request, "reply", result["text"])
                ]
        finally:
            service.terminate()
