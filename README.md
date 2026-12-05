# Featherfan · 游手好闲

把目标交代给一个助理，和它讨论方案，最后查收结果。Featherfan 把通信、工单和聊天接入放在同一仓库，三个模块可以分别使用。

| 模块 | 用途 | 依赖 |
| --- | --- | --- |
| [串门 Chuanmen](modules/chuanmen/) | 向已授权的 Herdr、Herdr Core 或 Rex 窗格传话，读取输出与就绪状态 | Python，所选宿主的 CLI |
| [张罗 Zhangluo](modules/zhangluo/) | 保存订单和讨论，按明确批准的方案派工，记录交接、收取结果 | Node.js、SQLite，执行窗格任务时调用串门 |
| [捎话 Shaohua](modules/shaohua/) | Bot 与 ChatGPT Dots 双向传信，通过可选 MCP 工具调用串门和张罗 | Python、Dots Bridge 依赖，可选 Secure MCP Tunnel |

## 在新机器上一键安装

**Apple Silicon macOS**：从官方 [GitHub Releases](https://github.com/Phoobobo/Featherfan/releases) 安装预构建包。不用 clone，不用安装 Python、Node、npm 或编译器。

```sh
curl -fsSL https://github.com/Phoobobo/Featherfan/releases/latest/download/install-macos.sh | sh
```

默认前缀安装后，新开的 zsh 可运行 `ff --version` 或 `featherfan --version`。安装器把路径追加在末尾，不覆盖已有同名命令，也不改变私有状态。当前窗口可运行 `export PATH="$PATH:$HOME/.local/share/featherfan-portable/bin"`。升级时在安装命令末尾将 `sh` 换成 `sh -s -- --update`。[Shell 设置、固定版本和离线安装](docs/portable-macos.md)。

### 源码安装（其他平台或指定开发提交）

以下命令安装默认分支。在功能 PR 中试用时，请使用[安装指引里的固定提交命令](docs/agent-setup.md#安装三个模块)。在装有 Git、Python 3.9+、curl 和 tar 的 macOS 或 Linux 上运行。安装三个模块并构建运行环境，无需 sudo。

```sh
src=$(mktemp -d) && git clone -q https://github.com/Phoobobo/Featherfan.git "$src" && sh "$src/setup"
```

默认入口是 `~/.local/share/featherfan-runtime/bin/featherfan`。新终端可用下面两行查看实际安装的源码提交，并打开配置帮助。

```sh
export PATH="$HOME/.local/share/featherfan-runtime/bin:$PATH"
featherfan --version
featherfan configure --help
```

每天首次调用 `featherfan` 时，后台检查官方 `trunk`，构建并验证新版本后切换入口。在你的终端运行 `featherfan update` 可立即同步更新。安装和更新只管理程序目录，窗格映射、工单和 OAuth 配置放在独立目录。新机器的宿主准备、指定窗格的一键配置、Dots 注册和真人验收见[交给 agent 安装](docs/agent-setup.md)和[GrokBot / Dots 测试卡](docs/manual-acceptance.md)。

## 先给一个窗格捎句话

在你自己的 Herdr 或 Rex 会话中启动编码 agent，保存宿主返回的实际地址。在本机创建一个私有的 `panes.json`。下例的 ID 需替换为你授权的现有目标。

```json
{
  "targets": {
    "writer": {
      "backend": "rex",
      "session": "session:11111111-1111-4111-8111-111111111111",
      "pane": "block:22222222-2222-4222-8222-222222222222",
      "agent": "pi"
    },
    "reviewer": {"backend": "hc", "pane": "t0example", "agent": "codex"}
  }
}
```

```sh
chmod 600 panes.json
export FEATHERFAN_PANES="$PWD/panes.json"
bin/featherfan chuanmen status writer
bin/featherfan chuanmen send writer '请想一个简单的验收例子。'
bin/featherfan chuanmen read writer
```

串门每次只定位指定地址。目标别名来自操作者的配置文件。CLI 发送成功表示输入已交给窗格，任务是否完成可以通过读回输出判断。Herdr Core 的条件发送要求 `idle`。如果 Pi 完成上一轮后停在 `done`，仍可读取结果，下一轮派工须选择报告 `idle` 的授权窗格。需要保存讨论和执行回执时，启动张罗。

## 通过一个入口下单

使用 Node.js 22.13 或更高版本构建协调器。工作目录中的状态与默认的 BAC、Herdr、Rex 和 Dots Bridge 配置独立。

```sh
(cd modules/zhangluo && npm ci --ignore-scripts && npm run build)
export FEATHERFAN_ORDER_TARGETS=writer,reviewer
bin/featherfan zhangluo serve --port 47231 --live
```

在另一个终端发起订单。以下示例中先用 `result` 收集 worker 提出的方案，讨论或修订后再允许执行。每次写入使用上一次返回的实际 revision；示例中的 0 和 1 对应初始订单和首份方案。

```sh
bin/featherfan order writer '草拟并检查发布说明中的升级步骤' --id release-notes
bin/featherfan propose release-notes --revision 0
bin/featherfan result release-notes
bin/featherfan note release-notes '我最关心旧版本怎么升级。'
bin/featherfan plan release-notes '核对旧版本入口，并给出一个可复现的升级例子。' --revision 1
bin/featherfan approve release-notes --revision 2
bin/featherfan result release-notes
bin/featherfan accept release-notes --revision 2
```

`show` 读取持久工单和当前执行目标；`result` 检查该派工的关联回执，未完成时可以稍后再取。`handoff` 可把工作交给另一条已授权的别名，并重新审定方案。只阅读窗格、读到一次 idle 和用户验收是三个不同的动作。传统 SuperBot 工单、证据和 BAC 兼容入口仍在张罗模块内。

## 按需接入 ChatGPT Dots

捎话可独立运行。用独立虚拟环境安装本仓的 Python 模块，消息客户端和 MCP 服务都使用该环境。

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install ./modules/shaohua
bin/featherfan shaohua --help
```

本地 Bot 通过捎话的 HTTP 接口发送请求。Dots 经 MCP 订阅消息，回复与 request ID 关联。要让 Dots 下单或读窗格，另行启用对应工具、指定允许的别名和操作，在 ChatGPT 中刷新工具。服务配置、Tunnel 接入和实际命令见[捎话文档](modules/shaohua/README.md)。

## 分别安装

仓库内的 `bin/featherfan` 可以直接运行，子命令只加载选中的模块。也可在虚拟环境中 `python -m pip install .` 安装入口，或单独安装 `./modules/chuanmen`、`./modules/shaohua`。安装版入口通过 PATH 寻找相应的命令。构建后的张罗可用 Node 直接启动或按其模块说明安装。使用独立执行环境即可保留系统已有工具。

[设计与验收](docs/architecture.md) · [上游出处和许可](docs/sources.md)
