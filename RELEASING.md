# Studio 源码同步与发行流程

2026-12-27：[`v1.1.0` 已公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.1.0)，重做教程笔记、字幕翻译和思维导图，发行源码提交为 `12f2055`，附件已匿名下载核对大小与 SHA-256，详见 [1.1.0 发布说明](docs/releases/1.1.0.md)。

历史记录（2026-12-26）：[`v1.0.2` 已作为可靠性与性能维护版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.0.2)，发行源码提交为 `364960a`，附件已匿名下载核对大小与 SHA-256，详见 [1.0.2 发布说明](docs/releases/1.0.2.md)。

历史记录（2026-12-22）：[`v1.0.1` 已作为正式稳定维护版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.0.1)（Obsidian 同步防误覆写与 OS 内核写锁、离线图文导出加固、笔记生成 HTTP 503 退避重试与 240s 默认超时、保存异常恢复与队列确认弹窗修复、本地原片重关联及转写前置校验），详见 [1.0.1 发布说明](docs/releases/1.0.1.md)。

历史记录（2026-12-13）：[`v0.7.0` 已作为正式版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.7.0)（中断任务恢复、Groq 免费版限流排队、Whisper VAD/语言/提示词选项、细粒度进度、笔记自动命名与改名、今日复习提醒、Obsidian/Anki 同步、混合检索、合集课程总览、运行状态页一键安装 FFmpeg、自动构建工作流及产物抽检/匿名下载核验），详见 [0.7.0 发布说明](docs/releases/0.7.0.md) 与 [0.7.0 验收记录](docs/releases/0.7.0-validation.md)。

历史记录（2026-12-08）：[`v0.6.2` 已作为正式版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.6.2)（DPAPI 跨机密钥恢复闭环与防静默清空、`/library/search` 三档排序与双入口统一导航、两阶段前端工程化性能优化与大库/字幕虚拟列表、5 项界面交互稳定性精修、公开 Windows x64 安装包与本机正式版无损实装），详见 [0.6.2 发布说明](docs/releases/0.6.2.md) 与 [0.6.2 验收记录](docs/releases/0.6.2-validation.md)。

历史记录（2026-12-06）：[`v0.6.1` 已作为正式版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.6.1)（桌面受控模式 `X-Studio-Token` 会话鉴权与 CORS 收紧、SQLite `WAL`/整库恢复安全、Windows DPAPI 跨机降级、前端核心类型门禁与全仓版本校验脚本、公开 Windows x64 安装包与本机正式版无损实装），详见 [0.6.1 发布说明](docs/releases/0.6.1.md) 与 [0.6.1 验收记录](docs/releases/0.6.1-validation.md)。

历史记录（2026-12-04）：[`v0.6.0` 已作为正式版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.6.0)（含知识助手全面重构、体验打磨、公开 Windows x64 安装包构建与本机正式版无损实装），详见 [0.6.0 发布说明](docs/releases/0.6.0.md) 与 [0.6.0 验收记录](docs/releases/0.6.0-validation.md)。

历史记录（2026-12-01）：[`v0.5.0` 已作为正式版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.5.0)，详见 [0.5.0 发布说明](docs/releases/0.5.0.md) 与 [0.5.0 验收记录](docs/releases/0.5.0-validation.md)。

历史记录（2026-11-27）：[`v0.4.2` 已作为正式版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.4.2)（含本机正式版无损实装、公开 Windows x64 安装包构建与匿名下载核验），详见 [0.4.2 发布说明](docs/releases/0.4.2.md) 与 [0.4.2 验收记录](docs/releases/0.4.2-validation.md)。

历史记录（2026-11-25）：`v0.4.1` 已完成源码定版、本机正式版无损实装与公开 Windows x64 安装包构建验收（待后续公开发行），详见 [0.4.1 发布说明](docs/releases/0.4.1.md)、[0.4.1 验收记录](docs/releases/0.4.1-validation.md) 与 [隔离环境真实验收报告](docs/0.4.0-fix-validation-2026-11-25/VALIDATION_REPORT.md)。

历史记录（2026-11-23）：`v0.4.0` 已作为正式版公开，详见 [0.4.0 发布说明](docs/releases/0.4.0.md) 与 [0.4.0 验收记录](docs/releases/0.4.0-validation.md)。

历史记录（2026-11-21）：`v0.3.0` 已作为正式版公开，详见 [0.3.0 发布说明](docs/releases/0.3.0.md) 与 [0.3.0 验收记录](docs/releases/0.3.0-validation.md)。

历史记录（2026-11-18）：`v0.2.0` 正式里程碑版本已公开，详见 [0.2.0 发布说明](docs/releases/0.2.0.md) 与 [0.2.0 验收记录](docs/releases/0.2.0-validation.md)。

历史记录（2026-10-31）：`v0.1.0-preview.31` 已作为预发行版公开。最终附件与新安装、旧包升级验证见 [preview.31 验收](docs/releases/0.1.0-preview.31-validation.md)。

历史记录（2026-10-12）：[`v0.1.0-preview.8` 已作为预发行版公开](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.1.0-preview.8)。源码、版本和独立安装包已完成安装/旧包升级验收，GitHub 检查与匿名附件/标签源码核验通过。累计内容见 [preview.8 发布说明](docs/releases/0.1.0-preview.8.md)，当时实测见[验证记录](docs/releases/0.1.0-preview.8-validation.md)。

## 源码同步边界

公开仓库从清理后的源码快照建立，不导入开发工作区的私人 Git 历史。后续在独立发布 checkout 逐文件对比应用源码、新增模块、依赖锁文件、必要测试和合成预览入口，不能整目录覆盖。

保留公开用户指南、首发验证资料、根目录 `PolyForm Noncommercial 1.0.0` 许可（`LICENSE`）、上游 MIT 版权声明与原文（`licenses/UPSTREAM-BiliNote-MIT-LICENSE.txt`）及 `licenses/`。当前公共展示视频位于 `doc/showcase/studio-0.6.2/`，配图位于 `doc/showcase/studio-0.2.0/`（并保留历史 `doc/showcase/studio-0.4.0/`、`studio-0.3.0/` 与 `studio-20261012/`），来源说明随资产保留。

不同步配置、Cookie、密钥、数据库、真实笔记、上传文件、缓存、日志、WebView2 数据、备份、构建产物、内部历史和本机部署截图。忽略规则不会移除已跟踪文件；检查实际 `BillNote_frontend` 拼写、已跟踪和新增文件。

执行前核对实际目录的 `git remote -v`、`git status --short --untracked-files=all` 和 `git diff --stat`。推送源码、标签或创建 Release 需要明确发布授权；发布说明草稿本身不是授权。

## 版本、身份与构建

以下应用入口统一对齐到当前发布版本（当前为 `1.1.0`），只更新应用自身版本，不能全局替换第三方版本：

- `BillNote_frontend/package.json`（前端主锁文件为 `pnpm-lock.yaml`，同步保留 `package-lock.json` 根包版本对齐）。
- `BillNote_frontend/src-tauri/Cargo.toml` 和 `Cargo.lock` 的 `app` 包。
- `BillNote_frontend/src-tauri/tauri.conf.json`。
- `BillNote_frontend/src/pages/SettingPage/about.tsx` 兜底版本字符串与 `backend/app/services/system_maintenance.py` 的 `APP_VERSION` 常量及兜底值。
- `tools/build_editions.py` 的 `VERSION`（唯一真值源）；安装构建工具从此导入。
- 统一校验与同步脚本：使用 `python tools/sync_version.py --check` 校验上述 10 处版本位点是否一致（CI 已自动执行）；发版升号时执行 `python tools/sync_version.py --version X.Y.Z --write` 精确同步应用自身版本，避免手工漏改或误改第三方依赖版本。

公开发行提供单一 Windows x64 安装版，入口为 `tools/build_studio_installer.py`。按 `--help` 提供专用依赖、工具链和 Node 路径；公共脚本不使用维护者机器的绝对路径。安装配置覆盖为 `com.bilinote.studio`、后端端口 38484，用户数据为 `%LOCALAPPDATA%\BiliNoteStudio`。普通源码默认 `.full` 身份不能代替安装配置。要让安装包带应用内自动更新，打包时加 `--updater-pubkey` 并提供签名私钥，发布时把安装包、`.sig` 和 `latest.json` 一起上传，见 [应用内自动更新](docs/studio/AUTO_UPDATE.md)。

浏览器扩展包用 `python tools/package_extension.py --output <目录>` 生成，不要手工打包（`1.0.0` 与 `1.0.1` 曾因此漏掉 `content.js`）。发布工作流会用它打包，并把扩展包和摘要一起放进发布草稿与 `SHA256SUMS.txt`。扩展代码有改动时同步提升 `browser_extension/manifest.json` 的版本。

不分发 Quick/Full 双版本或便携版，不内置 FFmpeg、PDF 导出/PyMuPDF、本地 Whisper或抖音链接下载。构建时重新核对冻结包裁剪；前端设置 `VITE_BILINOTE_DISTRIBUTION=installer` 和 `VITE_BILINOTE_LOCAL_WHISPER=0`。本机兼容部署工具不属于公开安装流程。

公开 `.github/workflows/checks.yml` 仅运行源码检查，不按标签自动发布。新增专项检查与 Studio 核心目录 TypeScript 静态类型门禁（`tsconfig.studio.json` / `pnpm run typecheck:studio`）由 `pnpm test:release` 统一运行；后端专项回归需要独立依赖和临时数据。全仓既有历史文件的 lint/TS 问题须如实记录，核心目录类型通过与构建通过不代表全仓无历史噪音。

## 验证和公开发布

1. 从最终发布快照构建，记录提交 SHA、工具链、依赖、构建参数及源码摘要；运行必要前后端回归和 Tauri 构建。
2. 验证新安装、首次启动、FFmpeg 缺失提示、退出和后端停止；确认程序/数据分离及与原版隔离。
3. 用实际公开 `preview.8` 安装包升级到新包，核对笔记、配置、阅读和聊天存储。模拟旧版本元数据不能替代实际旧包升级。运行旧安装器前，确认没有其他目录中的同名桌面进程；旧包的按名称结束进程行为不会被新源码修复。
4. 检查最终快照和附件的敏感信息、个人数据、素材来源与实际随包依赖许可，生成真实 `SHA256SUMS.txt`。
5. 独立保存新版本验证记录。根目录 `VALIDATION.md` 和 `VALIDATION.json` 属于 `preview.1`，不能改标题或旧哈希冒充新验收。
6. 核对授权、目标仓库、提交与工作流，再推送发行分支，创建 `v0.1.0-preview.31` 预发行草稿并上传实际附件。公开发布前核对标签指向与附件摘要。
7. 匿名下载附件，检查大小和 SHA-256、tag 对应提交、安装包版本及页面状态；通过后更新 README 和发布说明的状态与下载链接。

历史 preview.8 的源码同步、构建验收、推送、标签、公开附件及匿名下载核验均已完成，其发行源码提交为 `c8dbc37281868660b91d0d523372243619d4bafd`。保留该标签，不以新版覆盖历史附件或验证记录。
