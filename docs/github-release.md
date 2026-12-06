# 发布 macOS arm64 预构建包

安装和升级都使用[官方 Release 的一行命令](portable-macos.md#一行安装不需要-clone)，默认从 GitHub `releases/latest` 下载安装脚本。当前只发布原生 macOS arm64。

## 发一版

合并到 `trunk` 和普通 pull request 只跑测试。它们不构建官方 darwin-arm64 发布包，也不创建 GitHub Release。

官方打包和发布只在有人手动运行 **Publish Featherfan macOS arm64 release** 时发生。工作流文件必须已经在默认分支 `trunk` 上，运行者需要对这个仓库有写权限。没有额外的允许名单，也没有 Environment 审批。

1. 打开 Actions，选择 **Publish Featherfan macOS arm64 release**，点 **Run workflow**，分支选 `trunk`。版本留空时，发布号是最新稳定版的下一档补丁，例如已有 `v0.1.1` 时下一次是 `v0.1.2`。要别的版本，填写尚未使用、且高于已发布稳定版的一行 `vMAJOR.MINOR.PATCH`。各段是没有前导零的十进制数，不带预发布或构建后缀。
2. 同一次运行在 macOS arm64 上构建当前 `trunk` 提交，做离线安装和升级验收，核对归档 SHA-256，再创建 GitHub Release。tag 指向这次构建的提交。
3. 在 GitHub Releases 确认新版本标为 **Latest**，且包含 `install-macos.sh`、归档、归档的 `.sha256`、`release.json` 和 `acceptance.txt`。安装脚本固定下载该版本的归档。`acceptance.txt` 记录实测 macOS 版本和验收结果，范围为离线安装和升级。

```sh
gh workflow run "Publish Featherfan macOS arm64 release" --ref trunk
gh workflow run "Publish Featherfan macOS arm64 release" --ref trunk -f tag=v0.1.2
```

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

- 如果这次运行在创建草稿、Release 或 tag 之前失败，直接对当前 `trunk` 再运行一次。它会重新打包。`trunk` 已经前进时，对新的提交再运行。
- 如果同版本已有草稿或 tag，保留它们供排查，修复后用一个新的未使用版本再运行。上传中断或上传期间 `trunk` 前进都可能留下草稿。已发布的版本始终保留原有资产，修复也通过新版本交付。
