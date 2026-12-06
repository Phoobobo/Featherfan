# Featherfan · 游手好闲

把一件事交给已经在跑的助理：接管它的会话，讨论方案，再查收结果。通信（串门）、工单（张罗）和 Dots（捎话）在同一仓库，也可以分开用。

## 安装和更新

Apple Silicon macOS 用官方 Release。不必 clone，也不必自备 Python 或 Node。

```sh
curl -fsSL https://github.com/Phoobobo/Featherfan/releases/latest/download/install-macos.sh | sh
```

新开的 zsh 里可以用 `ff` 或 `featherfan`。当前窗口先执行 `export PATH="$PATH:$HOME/.local/share/featherfan-portable/bin"`。升级用同一条命令，末尾改为 `sh -s -- --update`，或在装好后运行 `featherfan update`。源码安装见[交给 agent 安装](docs/agent-setup.md)。Shell、固定版本和离线包见[macOS 预构建包](docs/portable-macos.md)。

## 接管一个 Rex 会话

`featherfan sessions` 只列出含有正在运行的非 shell agent 的 session。每条是 session ID 和 agent 名，没有 window 或 pane ID。只有 zsh、bash、ssh、login 之类 shell 的 session 不会出现。

```mermaid
flowchart TD
  list["featherfan sessions"] --> count{"这个 session 有几个 agent"}
  count -->|一个| one["configure --backend rex --session"]
  count -->|多个| many["再加上 --agent 精确名字"]
  one --> work["用别名查看状态并传话"]
  many --> work
```

只有一个 agent 时直接绑定，不必写 `--agent`。有多个时必须带 `--agent`，名字要完全一致，例如 `antigravity`（可执行文件是 `agy`）。缺少、对不上，或匹配到多个时，命令失败，错误里只有 `Rex session agents:` 和这些名字。

```sh
profile="$HOME/.config/featherfan/worker"
featherfan sessions
featherfan configure --dir "$profile" --backend rex --session "$REX_SESSION_ID" --target ff-accept
```

多个 agent 时在这条命令上加 `--agent antigravity`。配置写入新的私有目录，并记住窗格地址。选择过程本身不用填写 window 或 pane。

```sh
. "$profile/coordinator.sh"
featherfan chuanmen status ff-accept
featherfan chuanmen send ff-accept '请先给一个可以验收的小例子。'
```

之后可以用 `order`、`propose`、`approve` 和 `result` 走张罗工单。按窗格创建和捎话见[安装说明](docs/agent-setup.md)。

## 发布一个官方版本

合并到 `trunk` 只跑测试，不打 macOS 发布包，也不创建 GitHub Release。要发版时，用有写权限的账号打开 Actions 里的 **Publish Featherfan macOS arm64 release**，对 **trunk** 点 **Run workflow**。工作流文件进入默认分支 `trunk` 之后，这个按钮才会出现。

版本留空时，发布号是最新稳定版的下一档补丁：现在是 `v0.1.1`，下一次是 `v0.1.2`。也可以填写别的尚未使用、且更高的 `vMAJOR.MINOR.PATCH`。同一次运行会打包、做离线安装和升级验收，再发布该提交。

```sh
gh workflow run "Publish Featherfan macOS arm64 release" --ref trunk
gh workflow run "Publish Featherfan macOS arm64 release" --ref trunk -f tag=v0.1.2
```

失败后如何重跑见[发布说明](docs/github-release.md)。

## 模块

| 模块 | 作用 |
| --- | --- |
| [串门 Chuanmen](modules/chuanmen/) | 向已授权的窗格传话 |
| [张罗 Zhangluo](modules/zhangluo/) | 保存订单、批准的方案和回执 |
| [捎话 Shaohua](modules/shaohua/) | Bot 与 ChatGPT Dots 传信 |

[设计与验收](docs/architecture.md) · [上游出处和许可](docs/sources.md)
