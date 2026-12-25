# Zhangluo orders

Zhangluo runs as a loopback service beside Chuanmen. It uses the same SQLite database as the preserved SuperBot BAC ticket engine. Orders have their own records and do not submit to the BAC ticket API.

## Set up a dedicated worker

Configure Chuanmen with named Rex or managed Herdr targets first. Each target should be a dedicated coding-agent pane prepared for the intended workspace. Keep its scrollback private. Zhangluo reserves an assigned alias and pane within its state database, so use one Zhangluo instance per set of worker panes and avoid typing into a pane while it has a pending assignment.

Start the Featherfan launcher with an explicit target allowlist and a fresh state directory when testing.

```sh
FEATHERFAN_ORDER_TARGETS=work,review SUPERBOT_STATE=./data/zhangluo \
  featherfan zhangluo serve --port 47231 --live
```

The Featherfan launcher sets the paths to its bundled BAC and Chuanmen commands. A standalone Zhangluo can set `SUPERBOT_BAC_BIN` and `FEATHERFAN_CHUANMEN_BIN` explicitly. Chuanmen uses its own local target configuration and inherited operator environment. Only `--live` permits Zhangluo to send a proposal or execution prompt. The operator can still open, revise, and inspect orders without it.

The service listens on `127.0.0.1`. Set `SUPERBOT_TOKEN` if local requests should also require a bearer credential. Shaohua uses a separate `FEATHERFAN_BRIDGE_TOKEN` and writes the fixed `x-superbot-actor: dot` header. Set the same bridge credential and `FEATHERFAN_ZHANGLUO_TARGETS` alias subset in both services. Zhangluo requires a bridge alias in both the global and bridge lists. The bridge has no target access by default. A removed alias denies even existing orders on the next service start. Order ids are scoped to the operator or bridge owner, and an HTTP request cannot provide its own owner. Keep a bridge credential out of worker environments.

## From brief to reviewed result

```sh
featherfan zhangluo order create --id task-17 --target work --brief 'Add the missing readiness check'
featherfan zhangluo order note --id task-17 --note 'Use the existing readiness endpoint contract'
featherfan zhangluo order propose --id task-17 --revision 0
featherfan zhangluo order result --id task-17
```

Poll `result` until it returns `planned`, then read the saved plan and revision. Use `note` followed by `propose` to ask the worker for a revision, or use `plan --revision N --plan TEXT` to save a human-authored plan. Every plan revision advances the revision number. Approval applies only to the specific current revision. A worker-proposed revision can execute only on the backend and pane that produced it. If the configured alias changes, review and approve a new plan or hand off the order.

```sh
featherfan zhangluo order approve --id task-17 --revision 1
featherfan zhangluo order result --id task-17
featherfan zhangluo order accept --id task-17 --revision 1
```

Wait for `review` before accepting. Read the captured result and check its claims before choosing `accept`. Use a revised plan to request follow-up work, or `handoff --revision N --target review --reason TEXT` to select a different configured target. Handoff is available before dispatch or during review. It advances the revision, clears the current plan, and preserves the old target, receipts, plans, and results in history. The new target needs its own plan and explicit approval.

## Worker receipt

For either phase, Zhangluo checks the selected alias with Chuanmen and records the order id, owner, revision, backend, pane id, phase, and a random assignment id in SQLite before sending. It passes the recorded backend and pane to Chuanmen so target reconfiguration cannot redirect an in-progress submission to a new pane. Each prompt describes the phase and supplies the receipt id.

The worker responds normally and emits a short final plain-text receipt. For an illustrative assignment id, the output looks like this:

```text
FEATHERFAN-RESULT 1234567890abcdef1234567890abcdef
Readiness check printed ready for the isolated fixture.
FEATHERFAN-END 1234567890abcdef1234567890abcdef
```

Use the id from that turn. Put each marker on its own line outside code fences. Give the worker pane enough width for each 50-character marker and keep the body substantive and concise enough for the most recent 200 lines. A plan turn returns a proposed plan only. An execution turn returns a summary of the observed result and verification. The generated prompt gives the marker syntax and nonce separately, so an echoed prompt cannot supply matching marker lines.

When the pane reports `idle` or `done`, Zhangluo reads the assigned pane and accepts only a complete receipt bearing that assignment id. Only the text between the markers is saved or returned. Unrelated pane output stays in the pane, and a process status by itself does not advance the order. A matched execution receipt enters review for a human decision.

If Chuanmen confirms it declined before writing input, Zhangluo restores the previous order state and records the refusal in history. An operator can correct the issue and explicitly try again. An unknown submission outcome stays bound to the original pane in `dispatch_unknown`. If the server exits before recording an outcome, the durable `dispatching` assignment remains pending on restart. Either state can still collect the matching receipt. Repeating the same approval does not send a second turn. A pending assignment cannot be handed off while it still owns that pane.

## Loopback API

Success responses use `{"order":{...}}`. Revision starts at zero. `POST` bodies are JSON objects sent as `application/json`. `GET` reads persisted state. Briefs may use up to 2,000 characters and plans up to 4,000. The service saves notes in full and includes up to the most recent 1,000 characters of discussion in a proposal turn. Chuanmen submissions combine this input into a single-line prompt.

| Method and path | Body | Purpose |
| --- | --- | --- |
| `GET /v1/orders` | | List the caller's orders (`?pending=1` for active dispatches only) |
| `POST /v1/orders` | `{id,target,brief}` | Create a draft |
| `GET /v1/orders/:id` | | Inspect progress and history |
| `POST /v1/orders/:id/note` | `{note}` | Record feedback for the next proposal |
| `POST /v1/orders/:id/propose` | `{revision}` | Ask the configured worker for a plan |
| `POST /v1/orders/:id/plan` | `{revision,plan}` | Save a human-authored plan |
| `POST /v1/orders/:id/approve` | `{revision}` | Submit the approved plan once |
| `POST /v1/orders/:id/result` | `{}` | Poll the assigned worker for the current phase |
| `POST /v1/orders/:id/accept` | `{revision}` | Complete an order after human review |
| `POST /v1/orders/:id/handoff` | `{revision,target,reason}` | Reassign to a configured target |

## Proactive watching & Bot babysitting

When `zhangluo serve` runs, its background tick periodically collects pending orders (`dispatching`, `dispatched`, `dispatch_unknown`). On meaningful transitions (`proposal_received`, `result_received`, `order_blocked`, or `order_stalled` after `FEATHERFAN_ORDER_STALL_MS`, default 5 minutes):

- **Operator / GrokBot orders (`owner: "operator"`)**: Zhangluo enqueues a deduplicated outbox notification delivered to `SUPERBOT_BOT_URL` (push) or `/v1/inbox` (pull).
- **Dots orders (`owner: "dot"`)**: Shaohua's background `ZhangluoOrderWatcher` polls Zhangluo with the existing `FEATHERFAN_BRIDGE_TOKEN` (`FEATHERFAN_ORDER_WATCH_INTERVAL`, default 10s; optional `FEATHERFAN_ORDER_CHANNEL`) and wakes the subscribed Dot via an `app.message.created` MCP Event (`metadata.source="zhangluo"`).

Pair your GrokBot or Dots assistant with [skills/featherfan-orders/SKILL.md](../skills/featherfan-orders/SKILL.md) so the bot summarizes plans/results, escalates blocked panes, and still waits for explicit human approval and acceptance.

The bounded module tests use a local Chuanmen subprocess fixture, a loopback HTTP server, and isolated SQLite state. They exercise real command arguments and durable order transitions. A live coding agent, real pane, or Dots bridge requires separate acceptance.
