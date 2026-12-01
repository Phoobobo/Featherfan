# macOS arm64 预构建包：本机隔离验收记录

实测平台：原生 `arm64`，macOS `27.2.1`（`26B131`）。下列两包由同一打包提交 `2ee3c61cecf3b780d4bde3e2d952e8b590ea8c24` 构建，内含 CPython `3.12.13` 和 Node.js `22.23.5`。

| 包 | 源码提交 | 本次实测 archive SHA-256 |
| --- | --- | --- |
| A | `a83cc761c0c210a2eb0cafabbc0cbb5184f86d17` | `ff879e67d863c3e08947e8dc59eaaa61a9ea2b06fcfaefb902224f7d7751c856` |
| B | `2ee3c61cecf3b780d4bde3e2d952e8b590ea8c24` | `40032d4b18e67703c5f700fe7fb14921bbb6868cee5124255fcd8a4820b42d10` |

这些摘要只标识本次实测文件，不是独立重建的预期摘要或正式发布校验值。

按[复验步骤](portable-macos.md#构建与复验)运行 `sh ci/check.sh portable A.tar.gz B.tar.gz`：隔离的空 `PATH` 和新 `HOME` 下，安装到带空格的私有前缀，两个包的入口自检均通过。A 保存计划，B 经正常归档升级后由同一绝对入口读回计划；`panes.json` 字节相同，张罗使用同一 SQLite 状态目录：

```text
create: ff-portable-upgrade revision=1 state=planned
show: ff-portable-upgrade revision=1 state=planned
PASS: Featherfan a83cc761c0c210a2eb0cafabbc0cbb5184f86d17 -> Featherfan 2ee3c61cecf3b780d4bde3e2d952e8b590ea8c24; pane config and SQLite order preserved; no toolchain on PATH
```

同一打包提交另在新的源码与依赖目录跑过 `sh ci/check.sh`：张罗 lint、类型、构建和 12 个测试通过；Python 的 27 个 unittest、43 个捎话协议测试及 1 个集成测试通过。

**不覆盖：** 裸机/新 VM、浏览器下载后的 Gatekeeper 行为、真实宿主窗格、正式 GitHub Release、GrokBot/Dots 真人验收、其他 OS 和架构。
