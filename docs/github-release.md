# 发布 macOS arm64 预构建包

这是维护者流程；安装用户只需[一行安装命令](portable-macos.md#一行安装不需要-clone)。当前只发布原生 macOS arm64。不要把 PR artifact 当成 GitHub Release，也不要使用来自 fork 或未合入分支的构建。

1. 在官方仓库选取已合入 `trunk` 的提交和同一 SHA 的成功 `Featherfan macOS arm64 bundle` **push** 运行。确认该运行的预构建包安装与升级检查成功。
2. 从该运行下载 `featherfan-darwin-arm64`，准备版本固定的脚本和归档。以下变量由发布者按成功运行填写；示例版本 `v0.1.0` 必须尚未使用。

   ```sh
   set -eu
   repo=Phoobobo/Featherfan
   tag=v0.1.0
   run=REPLACE_WITH_TRUNK_BUILD_RUN_ID
   commit=REPLACE_WITH_FULL_TRUNK_COMMIT
   test "$(gh run view "$run" -R "$repo" --json workflowName,headBranch,headSha,event,conclusion \
     --jq '[.workflowName,.headBranch,.headSha,.event,.conclusion] | join("|")')" \
     = "Featherfan macOS arm64 bundle|trunk|$commit|push|success"
   stage=$(mktemp -d)
   gh run download "$run" -R "$repo" -n featherfan-darwin-arm64 -D "$stage/artifact"
   archive="featherfan-$commit-darwin-arm64.tar.gz"
   sh deploy/release/prepare-macos.sh "$tag" "$stage/artifact/$archive" "$stage/assets"
   cp "$stage/artifact/release.json" "$stage/artifact/acceptance.txt" "$stage/assets/"
   ```

3. 确认版本、资产和验收记录后，使用官方 GitHub Release 发布。不要通过覆盖同一 tag 的资产来更新安装脚本或归档；新内容走新版本。

   ```sh
   gh release create "$tag" -R "$repo" --target "$commit" --title "Featherfan $tag" --latest \
     --notes-file /absolute/path/to/release-notes.md "$stage"/assets/*
   ```

   Release notes 应列出实测 OS/架构、版本固定的安装 URL、归档和 `release.json`、SHA-256 的用途，并说明不包含 GrokBot/Dots 真人验收。`--latest` 仅用于可作为默认入口的稳定 Release。
4. 发布后在全新临时目录用公开 URL 验证实际下载和安装，避免改动本机原有安装：

   ```sh
   prefix=$(mktemp -d)
   curl -fsSL https://github.com/Phoobobo/Featherfan/releases/latest/download/install-macos.sh \
     | sh -s -- --prefix "$prefix"
   test "$("$prefix/bin/featherfan" --version)" = "Featherfan $commit"
   "$prefix/bin/featherfan" --release-info
   ```

   另可用 `releases/download/<tag>/install-macos.sh` 复核固定版本。用隔离前缀里的上一版验证线上 `--update`；不要用生产前缀。安验完可移除本次 `stage`、`prefix`，它们只包含本次打包和安装文件。
