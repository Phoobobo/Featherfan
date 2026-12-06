# macOS arm64 预构建包（首条发行路径）

此路径只面向 **原生 Apple Silicon**，不承诺 Intel macOS、Rosetta 或 Linux。以该资产随附的 `acceptance.txt` 中实际运行的 macOS 版本为准；没有声明最低 macOS 版本。本文不改变[旧源码安装](agent-setup.md)或各模块的独立安装方式。

## 发行物、来源和校验

安装用户从官方 [GitHub Releases](https://github.com/Phoobobo/Featherfan/releases) 获取 `install-macos.sh`，或直接下载 `featherfan-<完整源码提交>-darwin-arm64.tar.gz` 和同名 `.sha256`。每份安装脚本包含同一 Release 上固定的归档 URL、源码提交和 SHA-256；它先校验归档，再运行其中的安装器。`latest` 只决定下载哪份脚本，不参与后续归档选版。不要混用第三方镜像给出的脚本、归档和校验值。SHA-256 检查归档完整性，脚本本身的来源信任依赖官方 GitHub；此版没有独立签名或 macOS notarization 保证。

archive 自带串门、张罗、捎话和统一入口，含 CPython 3.12.13、捎话及可选 chat 所需的预构建 Python wheels、Node.js 22.23.5 和该 Node 自带的 SQLite。没有运行时 npm 依赖。不需要用户安装 Python、Node、npm、Git、Homebrew 或编译器，也不下载任何依赖；Rex、Herdr 或 Herdr Core 等宿主仍由用户另行准备。运行 `featherfan --release-info` 可核对源码提交、打包提交、平台和运行时版本。

## 一行安装（不需要 clone）

```sh
curl -fsSL https://github.com/Phoobobo/Featherfan/releases/latest/download/install-macos.sh | sh
```

打开一个新的 zsh 后，可用 `ff --version` 或 `featherfan --version`。`ff` 是同一 CLI 的短入口。安装器在默认前缀且 `SHELL` 为 zsh 时，向 `~/.zshrc`（或已导出的 `$ZDOTDIR/.zshrc`）追加一次带标记的 PATH 设置；不改已有内容、不跟随 `.zshrc` 符号链接，也不抢占此前的同名命令。当前 zsh 不会被子进程修改，若不想新开窗口，可运行：

```sh
export PATH="$PATH:$HOME/.local/share/featherfan-portable/bin"
ff --version
```

不希望安装器改 shell 配置，使用 `sh -s -- --no-shell-setup`。非 zsh、自定义 `--prefix` 或使用符号链接管理 `.zshrc` 时，手动追加 `<prefix>/bin` 或使用绝对入口。也可删除 `.zshrc` 中标记的 Featherfan 区块取消自动添加。

固定版本时，用 Release 页列出的 `releases/download/<tag>/install-macos.sh` 地址。想先审阅脚本，可以下载后再 `sh ./install-macos.sh`；自定义目录用 `sh -s -- --prefix /absolute/private/path`。首次安装用新的或空的 `0700` 私有目录；脚本不会覆盖其他旧安装、自动更新或启动服务。

显式升级时使用同一个官方入口，追加 `--update`（自定义前缀时同时带上原 `--prefix`）：

```sh
curl -fsSL https://github.com/Phoobobo/Featherfan/releases/latest/download/install-macos.sh | sh -s -- --update
```

## 从已安装的入口更新

```sh
"$HOME/.local/share/featherfan-portable/bin/featherfan" update
```

自定义前缀请使用该前缀下的 `bin/featherfan`。无参数的 `update` 查询官方 GitHub 仓库的最新稳定 Release，从同一发行标签下载 macOS arm64 归档和对应的 `.sha256`。更新器先校验归档，再解包、自检并切换到新版。如果发行归档的源码提交与当前版本相同，命令直接成功返回，省去归档和校验文件的下载。若最新版本不是已安装源码提交的后继，在线更新不会降级或跨分支切换；确实需要切换时可显式提供归档和 SHA-256。`featherfan update --help` 可离线查看用法。

公开发行的 `v0.1.0` 须先用上一节的官方脚本加 `--update`，升级到包含此命令的发行版。完成这一次升级后，就可直接使用已安装入口更新。

## 手动离线安装与更新

在下载目录，把 `archive` 设为实际的 `.tar.gz` 文件名。先在官方记录核对提交和对应的 `.sha256` 文件，再运行：

```sh
archive=featherfan-REPLACE_WITH_FULL_COMMIT-darwin-arm64.tar.gz
prefix="$HOME/.local/share/featherfan-portable"
( set -eu
  /usr/bin/shasum -a 256 -c "$archive.sha256"
  work=$(mktemp -d)
  /usr/bin/tar -xzf "$archive" -C "$work"
  "$work/featherfan-darwin-arm64/featherfan" install "$prefix"
)
ff="$prefix/bin/featherfan"
"$ff" --version
"$ff" chuanmen help
"$ff" zhangluo --help
"$ff" shaohua --help
```

首次安装用新建或空的 `0700` 私有目录。手动离线安装不编辑 shell 配置、不改默认 CLI，也不启动服务。同目录的 `ff` 与 `featherfan` 等效；`chuanmen`、`zhangluo` 和 `shaohua` 可直接调用各模块。核对完可移除刚才解开的临时副本。

升级时从同一官方来源取得新 archive 和该资产公布的 SHA-256，把路径和 64 位十六进制摘要传给已安装的入口：

```sh
"$ff" update "$downloaded_archive" "$published_sha256"
"$ff" --release-info
```

升级先核对 archive 摘要，解包并运行三个模块的入口自检，再原子切换 `current`。入口路径不变，旧版程序目录保留。请手动发起升级，按顺序在同一前缀安装或更新。长驻服务在正常重启后才用新版。请预留解包、暂存及保留旧版所需磁盘空间。

**复用 profile 和工单：** 程序前缀与私有配置及状态分开。继续加载原 profile，不要重新 `configure`；保留同一个 `SUPERBOT_STATE`、串门配置和捎话配置/数据库路径。若未使用 profile，保留既有绝对配置、状态路径（以及原工作目录对相对路径的含义）。从旧 `setup` 切换是并行安装到新前缀，再改用该绝对入口，不是对旧前缀执行包更新。在正常停服与备份后重启并核对原工单，避免两个服务同时打开同一份状态。

## 构建与复验

另见[已完成的本机隔离验收记录](portable-macos-evidence.md)。

构建机需要 macOS arm64、Git、uv（CI 固定为 0.11.3）和拉取公开依赖的网络。构建用指定提交的 `git archive`、当前已提交的打包代码、锁定并校验的 Python wheels、npm lockfile 和校验过的官方 Node 包。安装和升级不需要这些构建工具。更新 Python 锁时用该平台、同一 uv 和 CPython 版本，从 `modules/shaohua/pyproject.toml` 运行 `uv pip compile --extra chat --python-version 3.12.13 --only-binary :all: --generate-hashes --no-annotate --no-header`。

```sh
out=$(mktemp -d)
sh deploy/portable/build.sh a83cc761c0c210a2eb0cafabbc0cbb5184f86d17 "$out/a"
sh deploy/portable/build.sh HEAD "$out/b"
sh ci/check.sh portable "$out"/a/*.tar.gz "$out"/b/*.tar.gz
```

复验用全新的 HOME、临时目录及空 PATH。把生成的 Release 脚本送进 `sh -s`，用 `--archive` 提供 A/B 两个本地归档，验证首次安装、显式升级和同版本重复安装，并核对 manifest 和模块入口、生成独立串门配置。另用隔离的 zsh 配置验证默认 PATH、短入口、跳过配置和同名命令优先级。这个离线检查不验证 GitHub 下载 URL；正式发布后应另从官方 URL 复验。用已安装的入口和打包的张罗 HTTP/SQLite 代码开单、保存计划，升级到 B 后读取同一订单的 ID、revision、状态和计划，核对串门配置未变。只调用本次 loopback 测试服务；串门只解析配置，不访问宿主窗格，不做真实派工。这是隔离环境证据，不等于裸机或新 VM 的独立验收，也不等于[云端 GrokBot/Dots 真人验收](manual-acceptance.md)。
