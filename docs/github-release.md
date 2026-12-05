# 发布 macOS arm64 预构建包

安装和升级都使用[官方 Release 的一行命令](portable-macos.md#一行安装不需要-clone)，默认从 GitHub `releases/latest` 下载安装脚本。当前只发布原生 macOS arm64。

## 提升版本

1. 通过 PR 将 `deploy/release/version.txt` 改为尚未使用且高于所有已发布稳定版的版本。文件只写一行 `vMAJOR.MINOR.PATCH`，例如从现有的 `v0.1.0` 提升至 `v0.1.1`。各段使用十进制数字且无前导零，版本号不带预发布或构建后缀。
2. 合入官方仓库的 `trunk`。等该次 `push` 的 `Featherfan macOS arm64 bundle` 工作流成功，再查看 `Publish Featherfan macOS arm64 release` 工作流。发布使用通过离线安装和升级验收的同一提交及其构建产物。保留当前版本号即可继续合入常规变更。
3. 在 GitHub Releases 确认新版本标为 **Latest**，tag 指向已验收的提交，且包含 `install-macos.sh`、归档、归档的 `.sha256`、`release.json` 和 `acceptance.txt`。安装脚本固定下载该版本的归档。`acceptance.txt` 记录实测 macOS 版本和验收结果，范围为离线安装和升级。

如需复验公开下载，在 macOS arm64 上使用新的临时前缀。将 `commit` 设为已验收的完整 SHA。

```sh
prefix=$(mktemp -d)
curl -fsSL https://github.com/Phoobobo/Featherfan/releases/latest/download/install-macos.sh \
  | sh -s -- --prefix "$prefix"
test "$("$prefix/bin/featherfan" --version)" = "Featherfan $commit"
"$prefix/bin/featherfan" --release-info
```

固定版本可用 `releases/download/<tag>/install-macos.sh` 复验。先将上一版安装到另一个新的临时前缀，再用 `releases/latest` 的安装脚本和 `--update` 验证升级。

## 恢复失败的发布

- 如果构建失败，修复后通过 PR 合入并查看新提交的构建，或在当前提交上重跑原 `push` 构建。若原 artifact 已过期，保留版本号，通过新的 `trunk` 提交重新构建。发布器只接受官方仓库成功完成的 `trunk` push 构建，`workflow_dispatch` 构建无法触发发布。
- 如果发布工作流失败且尚未创建同版本的草稿、Release 或 tag，可以重新运行发布工作流，前提是成功的构建仍对应当前 `trunk`，其 artifact 仍有效。若 `trunk` 已推进，保留版本号并查看新提交对应的构建和发布结果。旧提交的发布运行会跳过。
- 如果同版本已有草稿或 tag，保留它们供排查，修复问题并通过 PR 提升到新的未使用版本。上传中断或上传期间 `trunk` 推进都可能留下草稿。已发布的版本始终保留原有资产，修复也通过新版本交付。
