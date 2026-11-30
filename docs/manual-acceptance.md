# Featherfan 真人验收卡

在运行 Featherfan 的机器上用真实 agent 窗格执行两张小单。GrokBot 和 ChatGPT Dots 分别发起自己的工单，在各自原对话收到结果。每张卡先提案，等你批准指定版本后执行，再等你确认结果后结单。

## 本机准备

使用一键安装和 `featherfan configure` 的机器，先按[安装指引](agent-setup.md)启动专用协调器和需要的桥接服务。下文所有 `bin/featherfan` 可换成安装版 `featherfan` 的绝对路径。使用配置时指定的端口、profile 与 worker 目录，直接从 A 或 B 开始。

使用源码 checkout 做准备时，下面的命令在 Mac 的 Featherfan checkout 根目录、为本次验收单独开的终端环境执行。给每次验收选空闲端口和新状态目录。

```sh
(cd modules/zhangluo && npm ci --ignore-scripts && npm run build)
export FF_ACCEPT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/featherfan-accept.XXXXXX")"
mkdir -m 700 "$FF_ACCEPT_DIR/worker"
export FEATHERFAN_PANES="$FF_ACCEPT_DIR/panes.json"
export SUPERBOT_STATE="$FF_ACCEPT_DIR/zhangluo"
export FEATHERFAN_ORDER_TARGETS=ff-accept
export FEATHERFAN_ZHANGLUO_URL=http://127.0.0.1:48231
```

1. 打开一条你明确授权的 Rex 或 Herdr 窗格，在 `$FF_ACCEPT_DIR/worker` 启动编码 agent。在私有 `panes.json` 中把 `ff-accept` 指向这条窗格的实际 backend、pane 和 agent。Rex 还需要实际 session ID。两个入口可顺序复用一条专用窗格，也可分别配置自己的窗格、协调器端口和状态目录。若复用，先完成一张单，确认窗格重新就绪，再运行另一张。 [串门目标配置](../modules/chuanmen/README.md)
2. 在独立控制终端运行 `bin/featherfan chuanmen status ff-accept`。核对 `ok=true`、`backend`、实际 `pane_id` 和 `ready=true`。建议用 Rex 或 Herdr 的专用 Codex 窗格。Herdr Core 要求 guarded send 时为 `idle`，提案后一直停在 `done` 只能收结果，无法继续派工。保持窗格足够宽，让 worker 回执标记各自占一行。
3. **GrokBot 入口**。GrokBot 是外部调用者，由 Mac 上配置的 worker 执行小单。给协调器和获准的 operator runner 配置同一个独立 `SUPERBOT_TOKEN`。确认 GrokBot 拥有可获准调用的 Mac CLI/HTTP 工具，或由你的本机 runner 执行接下来的命令。环回 URL 指向执行命令的那台机器。若没有直连工具，你可以逐步代跑并把真实 JSON 贴回 GrokBot。记录是 **GrokBot 工具直连** 还是 **人工 runner 转发**。使用现有 HTTP runner 时，调用本次张罗的 `/v1/orders` 接口，由 runner 注入凭据。 [张罗 loopback API](../modules/zhangluo/docs/featherfan-orders.md#loopback-api)
4. **Dots 入口**。启动协调器前，在协调器和 Shaohua 两边设 `FEATHERFAN_ZHANGLUO_TARGETS=ff-accept` 与同一个独立 `FEATHERFAN_BRIDGE_TOKEN`。这个 token 与 operator token 分开。Shaohua 使用上述数值环回 URL、独立 `bridge.toml` 和数据库，并保持 OAuth 启用。准备实际可达的 `/mcp` OAuth 连接、独立配置和准确的 OAuth callback，再启动 Shaohua。启用后重新授权 `featherfan:operate` 并刷新工具表。只显示 `gbb_*` 是旧连接，需要先切换。订单走张罗，可保持直接 `chuanmen_*` 工具关闭。若还要做下方往返测试，一并授权 `events:read` 和 `messages:reply`。 [Shaohua 配置与权限](../modules/shaohua/README.md#optional-featherfan-tools) · [OAuth 注册字段](../modules/shaohua/docs/reference.md#oauth-registration)
5. 从控制终端启动 `bin/featherfan zhangluo serve --port 48231 --live`。示例端口改成你的实际值，并与 `FEATHERFAN_ZHANGLUO_URL` 一致。`serve` 占用此终端。另开的操作者终端和 runner 使用本次指定的 Featherfan 入口与协调器 URL。Dots 以能看到第 B 段列出的张罗工具为就绪条件。只把本单回执贴到聊天，凭据、私有配置和无关窗格输出留在本机。 [张罗启动说明](../modules/zhangluo/docs/featherfan-orders.md#set-up-a-dedicated-worker)

## A · 直接粘贴给恢复额度后的 GrokBot

```text
请用我指定机器上的 Featherfan 做一张真人验收单。你是 GrokBot 调用者，由别名 ff-accept 的专用 worker 执行。请先确认你能否通过已授权的本机工具，使用我确认的 Featherfan 入口和本次协调器。下文的 featherfan 指安装版可执行文件，或 checkout 里的 bin/featherfan。请让 runner 使用已确认的实际路径。如果当前没有这项工具，只给我下一条命令，由我在这台机器的私有终端执行并把真实 JSON 贴回来；继续动作前等到这条返回。只使用 ff-accept 和本单，不查询其他会话。

请生成并显示一个新的 ff-grok- 开头的订单 ID，后续坚持使用这个 ID。通过 featherfan order ff-accept '<下面一段任务>' --id <ID> 开单，再通过 featherfan propose <ID> --revision <实际 revision> 请 worker 只提方案。任务是：在专用工作目录创建 grokbot-check.tsv。第一行是 item 和 units，用一个 tab 分列；三条数据按原序是 brick 与 7、rivet 与 11、seal 与 5。同样用 tab 分列。从磁盘重读文件，用 awk 计算数据行数和 units 的合计，回报文件名、实际验证命令和实际输出。工作只限当前专用目录。

用 featherfan result <ID> 收取提案。把计划、真实 order.id、revision 和计划派工回执标识发回这个 GrokBot 对话，然后停下来。若我要求改计划，先通过 featherfan note <ID> '<我的反馈>' 记录，再以最新 revision 发起 propose 并回到同一对话等待批准。只有我明确批准这个 ID 和 revision 后，才执行 featherfan approve <ID> --revision <批准的版本>。由你用同一入口收取与当前派工匹配的结果。若还在运行，稍后重复查询至多三次，再向我报告当前状态并等我说继续。把 order.id、owner、revision、assignment.id、backend、pane_id、result.assignmentId 和观察到的结果发回这个对话。只有我明确验收通过后，才执行 featherfan accept <ID> --revision <当前版本>，最后用 featherfan show <ID> 回报状态。请以真实工具回执为依据，遇到工具、授权或窗格错误就报告原始错误码并停在当前步骤。
```

## B · 直接粘贴给 ChatGPT Dots

```text
请在这条对话用刚刷新并授权的 Shaohua 张罗工具做一张真人验收单。先确认你看到 zhangluo_order、zhangluo_propose、zhangluo_result、zhangluo_approve、zhangluo_accept 和 zhangluo_refresh；如果只看到旧的 gbb 工具或缺少张罗工具，请报告并等我处理连接。只用 ff-accept 和本单，不查询其他会话。

请生成并显示一个新的 ff-dot- 开头的订单 ID，后续坚持使用这个 ID。用 zhangluo_order 开单，参数是 id、target="ff-accept" 和 brief。任务是：在专用工作目录创建 dots-check.txt，每行一个词，按原序写入 cedar、birch、cedar、ash。从磁盘重读文件，用 LC_ALL=C sort -u 验证排序后的唯一项，并报告文件名、原始行数、唯一项个数、排序结果及实际验证命令。工作只限当前专用目录。

先用 zhangluo_propose(id, revision) 请 worker 只提方案，用 zhangluo_result(id) 收取。把计划、真实 order.id、revision 和计划派工回执标识发回这条 Dots 对话，然后停下来。若我要求改计划，用 zhangluo_note(id, note) 记录我的反馈，按最新 revision 重新 propose。只有我明确批准这个 ID 和 revision 后，才调用 zhangluo_approve(id, revision)。继续在这个对话用 zhangluo_result(id) 取回匹配的结果。若还在运行，稍后重复查询至多三次，再向我报告当前状态并等我说继续。收取后展示 order.id、revision、assignment.id、backend、pane_id、result.assignmentId 和实际验证结果。只有我明确验收通过后，才调用 zhangluo_accept(id, revision)，再用 zhangluo_refresh(id) 回报状态。请以真实工具回执为依据，遇到工具、授权或窗格错误就报告原始错误码并停在当前步骤。
```

## 操作者验收

这部分留在操作者手里。两个预期值是独立的核对标准。

| 工单 | 从本次 worker 的专用工作目录独立复核 | 期望 |
| --- | --- | --- |
| GrokBot | `awk -F '\t' 'NR > 1 { n++; sum += $2 } END { print n, sum }' grokbot-check.tsv` | 输出 `3 23`。表头为 `item`、`units`，原始文件含表头共 4 行。 |
| Dots | `wc -l < dots-check.txt`、`LC_ALL=C sort -u dots-check.txt`、`LC_ALL=C sort -u dots-check.txt \| wc -l` | 原始文件 4 行，唯一项 3 行，依次为 `ash`、`birch`、`cedar`。 |

- 提案派工后先保存返回的 `order.assignment`，特别是 `id`、`phase=plan`、`revision`、`backend` 和 `pane_id`。收取提案后，`order.state=planned`，实际 revision 前进，当前 assignment 会清空。对照计划和授权窗格后，在**发起该单的原对话**发 `我批准订单 <ID> 的 revision <N>，请执行此版本。` 若要求修改方案，用反馈讨论替代这条批准消息，审核新版本后再批准。
- 执行收取后，在原对话核对 `order.state=review`。`order.assignment.phase` 应为 `execute`，其 `id` 应与 `order.result.assignmentId` 一致，且与计划派工 ID 不同。核对 assignment/result 的 `orderId`、`revision`、`target`、`backend`、`pane_id` 都匹配本单和实际授权窗格。执行 revision 应是批准的版本。复核文件和验证输出后，在原对话发 `我验收订单 <ID> 的 revision <N>，请结单。` 从同一入口最后读到 `completed`。
- 记录本次 task（任务名与 `order.id`）、两轮 revision/assignment、`owner`、backend/pane、文件验证结果、原对话回执时间（UTC+8）、源码 commit 与机器。GrokBot 走 operator CLI/HTTP，`order.owner` 应为 `operator`。Dots 的 `owner=dot` 由张罗凭据绑定并由 Shaohua 核验，MCP 输出省略该字段。两张单分别记录在各自发起的原对话。窗格和会话标识只留在私有证据中，公开摘要可打码。 [张罗状态与 worker 回执](../modules/zhangluo/docs/featherfan-orders.md#worker-receipt) · [Shaohua 的身份核验与结果投影](../modules/shaohua/src/dots_bridge/featherfan.py)

| 现象 | 定位下一步 |
| --- | --- |
| GrokBot 无 Mac runner，或 runner 连接不了 | 先确认执行端确实在 Mac，使用本次协调器 URL，runner 持有本次 operator 授权。人工代跑时标为人工 runner 转发。 |
| Dots 缺工具、403/401，或 `target-not-allowed` | 查独立注册路由是否通到 Shaohua，OAuth grant 是否包含 `featherfan:operate`，并刷新工具。核对两边 bridge 凭据和 `FEATHERFAN_ZHANGLUO_TARGETS`，以及张罗 `FEATHERFAN_ORDER_TARGETS`。 |
| `target-not-ready`、`agent_mismatch` 或 `self_target` | 只看本次授权窗格的 `chuanmen status ff-accept` 与界面。确认配置 agent 匹配、composer 为空、协调器（或 runner）从另一个控制终端发起。 |
| `stale-revision` 或 `target-changed` | 用同一入口 `show` / `zhangluo_refresh` 核对当前工单。重新审定当前窗格和方案，重新取得针对该版本的批准。 |
| `dispatching`、`dispatch_unknown` 或一直没有结果 | 等工作结束后，从同一入口再用 `result` 收取本次 assignment。若待查，仅检查本次 pane 的回执标记、宽度与实际任务输出。保留原派工记录，排清交付前保持本单待确认。 |
| 状态就绪、HTTP 已接收，或只出现聊天摘要 | 作为过程证据保留。验收要同时看到匹配的 agent 原始回执、独立复核和同一入口的 `completed`。 |

## 可选 · Bot 发给 Dot，Dot 回到同一个 request_id

这条检查 Shaohua 双向消息，可独立运行。先在专用 Dots 对话粘贴：

```text
请经当前 Shaohua 订阅 app.message.created，arguments.channel 设为 ff-accept-roundtrip。收到本次实际事件后，读出 data.request_id，先用 report_progress(request_id, text, idempotency_key) 写一条「收到原始请求」进度，再用 reply_to_app(request_id, text) 把计算结果回给原始 Bot 请求。两次都用事件里同一个 request_id。进度 key 在本请求内保持稳定。请在这条 Dots 对话报告事件的实际 request_id 和两个工具的真实返回。
```

在本机使用这次独立配置运行 `bin/featherfan shaohua --config "$FF_ACCEPT_DIR/bridge.toml" subscriptions`。选定频道 `ff-accept-roundtrip` 对应的订阅 `id`，存为 `FF_SUB_ID`。准备本次唯一的 `FF_RT_KEY`，例如 `ff-roundtrip-` 后跟本次 UTC 时间。以下命令由原发 Bot 的本机 runner 执行；若你自己运行，证据里写「本机应用客户端」。

```sh
bin/featherfan shaohua --config "$FF_ACCEPT_DIR/bridge.toml" send \
  '请把单词 oak 转成大写，最终回复只写转换后的单词。' \
  --channel ff-accept-roundtrip --subscription-id "$FF_SUB_ID" \
  --idempotency-key "$FF_RT_KEY" --wait --timeout 120
```

首份 JSON 是 `POST /api/messages` 的返回，保存真实 `request_id` 和 `subscription_id`。之后核对 Dot 看到的 `data.request_id`、工具入参和原发端取回的 `request_id` 相同。最终消息应是 `reply_status=replied`、`reply=OAK`。若等待超时，保存首次的 ID，之后通过 `bin/featherfan shaohua --config "$FF_ACCEPT_DIR/bridge.toml" get <REQUEST_ID>` 取回原请求。需要核对进度时，用已获准的本机 HTTP 客户端读取 `GET /api/messages/<REQUEST_ID>/responses`，检查 `messages` 里的 `kind=progress` 和 `kind=reply` 都联到此 ID。`delivery_status=accepted` 是 webhook 接收证据，真正回信以 `reply_status=replied` 为准。 [Shaohua HTTP 和订阅契约](../modules/shaohua/docs/reference.md#http-api)
