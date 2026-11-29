# Shaohua

Shaohua (捎话) connects a ChatGPT Dot and a Bot application over MCP Events and HTTP. The application can send a request to a Dot subscription and read durable progress and final replies. A Dot can also send messages to the application without a pending request. Both directions work with Shaohua alone.

Shaohua derives from Phoobobo’s `dots-tunnel-bridge`, a fork of uezo’s `dots-bridge`. The Python API remains under `dots_bridge`, and `dots-bridge` is a compatibility spelling for the `shaohua` CLI. [Tunnel fork](https://github.com/Phoobobo/dots-tunnel-bridge) · [MIT license](LICENSE) · [Upstream README](docs/UPSTREAM_README.md) · [HTTP and Python reference](docs/reference.md)

## Run one bridge for one Dot

Install in a Python 3.11+ virtual environment. Use a new directory for the configuration and SQLite database.

```sh
python3 -m venv /path/to/shaohua-venv
/path/to/shaohua-venv/bin/pip install ./modules/shaohua
/path/to/shaohua-venv/bin/shaohua --config /path/to/new/bridge.toml init \
  --public-url https://shaohua.example.org
/path/to/shaohua-venv/bin/shaohua --config /path/to/new/bridge.toml serve
```

For a public MCP endpoint, keep the default OAuth mode and serve HTTPS through the configured origin. Bind the Python application to loopback when terminating TLS in a reverse proxy. Set `redirect_uri` to the exact callback from the Dot's MCP registration and retain the configured `client_id` there. The generated `owner_key` is for local owner consent, the `api_key` is the separate application HTTP bearer, and the `storage_key` protects subscription secrets at rest. Keep the config, database, and environment private.

For ordinary messaging through an OpenAI Secure MCP Tunnel, initialize the origin with `http://127.0.0.1:8765`, keep the server listening on loopback, and start it with `DOTS_BRIDGE_NO_AUTH=1`. Point a dedicated tunnel at `/mcp` using the [example profile](deploy/dot.yaml.template) and use **No authentication** in the ChatGPT registration. Treat the local listener and tunnel registration as trusted. The application HTTP API still requires its bearer token. Featherfan tools require OAuth, so leave `DOTS_BRIDGE_NO_AUTH` unset whenever they are enabled.

## Send, follow progress, and get the final reply

1. In the Dot conversation, authorize it to subscribe to `app.message.created` and specify a channel such as `default`. Shaohua verifies the HTTPS callback before storing the subscription. Refresh the subscription when it expires.
2. Send the request with `shaohua --config /path/to/new/bridge.toml send 'Summarize this report' --channel default --wait`. Supply `--subscription-id` if multiple subscriptions share the channel. Use the printed request ID with `shaohua ... get REQUEST_ID` to resume after exiting the wait.
3. The Dot can call `report_progress` with that ID and a fresh idempotency key per update. It calls `reply_to_app` with the same ID and its final reply. These records are durable and available through the [application inbox API](docs/reference.md). The Dot can also call `send_to_app` for standalone, owner-authorized messages.

A webhook `accepted` delivery means the receiving service accepted the HTTP event. The request becomes `replied` when Shaohua records `reply_to_app`. Fetch progress and replies with `GET /api/messages/REQUEST_ID/responses`, or consume the application inbox at `GET /api/received` with a durable cursor. The [local dotctl helper](local/dotctl) remains available with an explicit `DOTCTL_CONFIG`.

## Optional Featherfan tools

Set the environment for the Shaohua process, restart it, and reauthorize with the `featherfan:operate` OAuth scope. Refresh the tool list in the Dot's ChatGPT registration. An existing grant for ordinary messaging retains its original scopes. Use a separate bridge instance, registration, credentials, database and alias policy for each independently authorized Dot.

### Chuanmen pane access

```sh
export FEATHERFAN_CHUANMEN_BIN=/path/to/venv/bin/chuanmen
export FEATHERFAN_PANES=/path/to/explicit/panes.json
export FEATHERFAN_CHUANMEN_ACCESS='{"writer":["read","send","status"],"reviewer":["status"]}'
```

Shaohua registers `chuanmen_read(target, lines)`, `chuanmen_send(target, text)` and `chuanmen_status(target)` only for actions granted on at least one alias. It checks each call against the per-alias grant before invoking the configured CLI by argument vector. Use `FEATHERFAN_PANES` to map aliases to the operator's specific panes. Set the backend's isolated runtime environment such as `HC_SOCKET`, `HERDR_SOCKET_PATH` or `REX_SERVER` on the Shaohua service when using dedicated local sockets. The old `gbb_*` tools and `/herdr/webhook` route were retired. See the [migration note](docs/HERDR.md).

### Zhangluo orders

```sh
export FEATHERFAN_ZHANGLUO_URL=http://127.0.0.1:9831
export FEATHERFAN_ZHANGLUO_TARGETS=writer,reviewer
# Supply FEATHERFAN_BRIDGE_TOKEN privately to both processes.
```

Use the actual loopback URL of your Zhangluo process. Shaohua accepts a numeric loopback HTTP origin and uses the separately configured bridge token with a fixed `dot` actor. Set the same `FEATHERFAN_ZHANGLUO_TARGETS` and `FEATHERFAN_BRIDGE_TOKEN` on both services. On Zhangluo, this Dot grant must be a subset of `FEATHERFAN_ORDER_TARGETS`. Both services check that grant for the order's current target and for new orders and handoffs.

| Tool | Required inputs | Purpose |
| --- | --- | --- |
| `zhangluo_order` | `id`, `target`, `brief` | Create a draft with a stable order ID. |
| `zhangluo_plan` | `id`, `plan`, `revision` | Save a plan for review. |
| `zhangluo_propose` | `id`, `revision` | Ask the assigned agent for a plan. Collect it with `zhangluo_result`. |
| `zhangluo_approve` | `id`, `revision` | Dispatch the reviewed plan after the user approves that revision. |
| `zhangluo_result` | `id` | Poll and collect an available plan or implementation result. |
| `zhangluo_refresh` | `id` | Read persisted state, revision and any collected result. |
| `zhangluo_accept` | `id`, `revision` | Complete the order after the user accepts the result. |
| `zhangluo_note` | `id`, `note` | Record a note in the order history. |
| `zhangluo_handoff` | `id`, `target`, `revision`, `reason` | Move eligible work to another allowed alias. |
| `zhangluo_notify_result` | `id`, `request_id` | Queue a collected final result to the linked Bot request's exact Dot subscription. |

Use the `revision` returned by the latest tool call. The order status and collected result are returned directly to the Dot that called the tool. The Dot can poll `zhangluo_result` in that conversation even when an external Bot inbox is absent.

For a Bot-originated order, the Bot may set `metadata.featherfan_order_id` to its order ID when submitting the original `/api/messages` request. Once work is collected, `zhangluo_notify_result` can queue an asynchronous, deduplicated `app.message.created` event for that request's active subscription. The event includes the order ID and original request ID. Long result notifications are marked `truncated`; obtain the complete result with `zhangluo_refresh`. The notification requires `featherfan:operate`, `events:read`, and `messages:reply`. It is an explicit tool call. For the original Bot to receive a durable final reply, the Dot calls `reply_to_app` with the original request ID.
