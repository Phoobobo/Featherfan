# 把一台新机器交给 Featherfan

Apple Silicon macOS 优先用 [GitHub Release 一行安装](portable-macos.md#一行安装不需要-clone)：无需 clone，不用装 Python、Node 或编译器。以下 `sh setup` 仍是旧源码安装路径；两种路径都不替代最后的真实 GrokBot/Dots 验收。

## 直接交给安装 agent

> 请在这台机器为当前用户安装 Phoobobo/Featherfan 的串门、张罗和捎话，使用仓库的 `sh setup` 和独立 profile，启用每日自动更新。按我选的 Rex、Herdr 或 Herdr Core 准备一个专用 worker；记录新建窗格的实际 ID，别名用 `ff-accept`。配好允许 GrokBot 使用的本机 runner 和张罗。如果我提供 Dots 的专用 HTTPS origin 和注册 callback，也准备 Shaohua 的 OAuth 配置。遇到宿主登录、Dot 授权或无本机 runner 时告诉我具体缺哪一步。只用这条窗格。在原对话报告实际版本 SHA、可执行文件路径、三模块检查、目标的就绪状态，以及 GrokBot 和 Dots 各自的连通证据。保留配置和凭据在本机。工单验收使用仓库的两张真人测试卡。

## 安装三个模块

在目标机器的普通用户账户执行。若你从尚未合入的功能 PR 打开本页，请把 PR 当前的完整 head SHA 交给安装 agent。初次 clone 后、运行 setup 前切到该提交；下方的固定版本命令适用于这种情况。

支持 macOS 与 Linux 的 x86-64、ARM64。运行引导程序需要 POSIX shell、Git、Python 3.9+、curl、tar、系统 CA 证书，以及访问 GitHub、PyPI 和 npm 的网络。在没有基础工具的 Ubuntu/Debian 上，可用系统包管理器安装 `git python3 curl tar ca-certificates`。macOS 若缺 Git，先安装 Apple Command Line Tools；若已有 Homebrew，可用 `brew install git python@3.12` 并将 `$(brew --prefix python@3.12)/libexec/bin` 加入这次安装的 PATH。

```sh
src=$(mktemp -d) && git clone -q https://github.com/Phoobobo/Featherfan.git "$src" && sh "$src/setup"
```

`setup` 使用该 checkout 的已提交 HEAD。安装指定版本时，用下面一条命令，`FF_COMMIT` 由机主提供。

```sh
src=$(mktemp -d) && git clone -q https://github.com/Phoobobo/Featherfan.git "$src" && git -C "$src" checkout -q --detach "${FF_COMMIT:?set FF_COMMIT to the reviewed full Git SHA}" && sh "$src/setup"
```

可在运行前设置绝对路径 `FEATHERFAN_INSTALL_ROOT` 指定私有安装目录。无需保留初次 clone。正常安装会检查三模块的入口，复用可用运行时，或在安装前缀内准备 Python 和 Node。Linux 自动下载工具链要求 glibc。程序存放在独立版本目录，保留历史版本。每次源码更新会重新解析 Shaohua 声明范围内的 Python 依赖，Node 使用仓库的 npm lockfile。

```sh
export PATH="${FEATHERFAN_INSTALL_ROOT:-$HOME/.local/share/featherfan-runtime}/bin:$PATH"
featherfan --version
featherfan chuanmen help
featherfan zhangluo --help
featherfan shaohua --help
```

为下一次登录和服务启动保留这个绝对入口。每天本机首次使用顶层命令会在后台检查官方 `trunk`，本次命令可以立即执行。要现在更新，运行 `featherfan update`，并再次查看 `--version`。更新只采用当前安装提交的后继，且构建及模块自检成功才切换；日志在安装根的 `.installer/last-update.log`。验收时可设 `FEATHERFAN_AUTO_UPDATE=0` 固定版本。长驻服务在方便时用同一入口重新启动后才使用新版；机器一直只运行服务时，可将 `featherfan update` 加入自己的定时任务。网络或前置工具不满足时，保留真实错误和当前 SHA 以便诊断。

## 配置执行端

1. 准备一个支持的宿主和一个实际登录、可以处理提示的 worker。macOS 可以用 Rex 或 Herdr，Linux 请依各宿主支持的平台选择。只在本次新建的空工作目录开专用窗格；从创建回执取得准确的 session 和 pane/block ID。已在使用的宿主可以直接复用。在需要用户账户授权的步骤由机主完成。 [Rex 安装](https://www.superlogical.com/rex/docs/installation) · [Herdr 安装](https://herdr.dev/tui/docs/installation/) · [Herdr Core](https://github.com/herdrdev/herdr-core)
2. 把目标和权限一次写进新 profile。以下以 Rex 中的 Codex 为例，替换环境变量为刚取得的实际 ID。Herdr 用 `--backend herdr --pane <workspace:pane>`，Herdr Core 用 `--backend hc --pane <terminal_id>`，这两种均省略 `--session`。若在此机器使用 Dots，第一次配置时追加下一节的两个参数。

   ```sh
   profile="$HOME/.config/featherfan/acceptance"
   featherfan configure --dir "$profile" --backend rex --session "$REX_WORKER_SESSION" \
     --pane "$REX_WORKER_BLOCK" --agent codex --target ff-accept --port 48231
   ```

   工具调用串门验证目标配置的格式，在新目录写入窗格映射和服务所需的私有环境文件。已有 profile 可直接复用，程序更新时也保留。换窗格或增设独立 Dots 注册时可创建另一套 profile。配置阶段不会启动服务。
3. 在控制终端从这个 profile 启动张罗。使用和上面一致的端口。将 worker 放在另一个窗格。然后在专门的 **operator runner** 的启动环境只加载 `operator.sh`。它可以转发 Featherfan CLI 或工单 HTTP 请求。云端 GrokBot 需要实际获准调用该 runner；运行在另一台电脑上的 GrokBot 无法直接访问这台机器的环回地址。 [Grok Bot 运行环境](https://docs.x.ai/grok-bot/get-started)

   ```sh
   . "$profile/coordinator.sh"
   featherfan chuanmen status ff-accept
   featherfan zhangluo serve --port 48231 --live
   ```

   仅当 `status` 返回预期 backend、pane_id 和 `ready=true` 时派工。若采用仅限本机的张罗工单接口，从本次机器的 operator runner 就能调用，无需外部 webhook URL。

### Rex：按 session 接管

`featherfan sessions` 列出可以接管的 Rex session。每条只有 session ID 和其中的 agent 名，没有 window 或 pane ID。只有 shell（包括 zsh、bash、ssh、login）的 session 不会出现。命令不读取终端内容，也不使用当前焦点：

```sh
featherfan sessions
```

一个 session 里只有一个非 shell agent 时，直接绑定该窗格，不必先写 `--agent`：

```sh
featherfan configure --dir "$profile" --backend rex --session "$REX_SESSION_ID" \
  --target ff-accept
```

同一个 session 里有多个 agent（例如 Codex 和 antigravity）时必须带 `--agent`，名字要与其中一个完全一致。缺少、对不上，或不止一个匹配时，命令失败，错误里只列出 agent 名：

```sh
featherfan configure --dir "$profile" --backend rex --session "$REX_SESSION_ID" \
  --agent antigravity --target ff-accept
```

Antigravity 的状态名是 `antigravity`，可执行文件是 `agy`。配置里保存的仍是 Chuanmen 需要的 session 和 pane ID；选择过程本身不要求操作者提供 window 或 pane。

已经知道 window 时，`panes` 仍只输出该标签页的 pane ID。交互选择（回车取消）也还在：

```sh
featherfan panes --session "$REX_SESSION_ID" --window "$REX_WINDOW_ID"
featherfan configure --dir "$profile" --backend rex --session "$REX_SESSION_ID" \
  --window "$REX_WINDOW_ID" --choose-pane --agent codex --target ff-accept
```

要开一个新 worker，给出同标签页内的精确锚点和绝对工作目录。`--agent` 可以是任何已安装的非 shell 程序；`antigravity` 会启动 `agy`。此命令不启动协调器，也不发任务：

```sh
featherfan configure --dir "$profile" --backend rex --session "$REX_SESSION_ID" \
  --window "$REX_WINDOW_ID" --create-pane --anchor "$REX_ANCHOR_ID" \
  --cwd "$WORKER_DIR" --agent codex --target ff-accept
```

成功后 profile 绑定 Rex 回执中的新 pane ID，现有 profile 不会被覆盖。只有 `chuanmen status ff-accept` 确认就绪后才派工。若创建回执不确定，先查看该授权标签页，别直接重试；如果窗格已创建，可用原有 `--pane` 方式关联。Herdr 和 Herdr Core 仍使用显式 `--pane`。这些命令不通过 Dots 或远程工单接口开放。

## 连接 ChatGPT Dots

准备一个独立的 HTTPS origin、到本机 Shaohua 的 HTTPS 反向代理，以及 ChatGPT 这次 MCP 注册给出的准确 callback。endpoint 是该 origin 下的 `/mcp`。在首次 `featherfan configure` 命令末尾追加：

```sh
--dots-origin "$DOTS_PUBLIC_ORIGIN" --dots-callback "$DOTS_OAUTH_CALLBACK"
```

配置器为这次安装生成独立的 operator、bridge 和 OAuth 材料，按角色写入私有文件；请让服务加载相应的文件。直接窗格操作默认关闭，订单只授权给指定别名。机主在专用 OAuth 注册中完成同意并刷新工具列表。用两个独立控制终端分别运行张罗和下面的 Shaohua 命令。Shaohua 默认监听 127.0.0.1:8765。要与已有服务并存，在配置命令中加 `--dots-port 48765`，再将反向代理连接到这个专用端口。

```sh
profile="$HOME/.config/featherfan/acceptance"
. "$profile/dots.sh"
featherfan shaohua --config "$profile/bridge.toml" serve
```

在 ChatGPT 为此连接授予 `featherfan:operate`，刷新后确认 `zhangluo_order`、`zhangluo_propose`、`zhangluo_approve`、`zhangluo_result`、`zhangluo_accept` 和 `zhangluo_refresh` 可见。普通消息的 no-auth tunnel 配置只支持传信。如也要测 GrokBot→Dot→GrokBot 的异步回信，需要为该 Dot 授予 `events:read`、`messages:reply` 并建立订阅。 [Shaohua 注册和启动](../modules/shaohua/README.md)

## 交付

分别记录安装 SHA、本机专用目标的实际就绪状态、GrokBot 原对话的工单回执和 Dots 原对话的回执。工单测试的计划审批和最终验收均由机主在同一入口完成。若要测试跨入口回信，再核对原始 `request_id`。[可复制的真人测试卡](manual-acceptance.md)
