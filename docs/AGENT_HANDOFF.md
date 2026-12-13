# BiliNote Studio：Agent 接手说明

整理日期：2026-12-13（UTC）。

## 当前仓库状态与版本口径

- **主开发工作区与 GitHub 公开正式版已对齐 `0.7.0`（本机正式版保留运行 `f30a0d7` / 标号 `0.6.2`）**：
  - `e:\agy work\bilinote studio` 已完成 14 条演进分支与发布工程的整合合并（`f30a0d7`），并完成 `0.7.0` 版本号对齐（`2c7eeca`）、GitHub Actions Windows x64 NSIS 安装包构建、`7z` 解包零泄露/裁剪审计、`38484` 洁净运行时实测、`v0.7.0` 公开发布及匿名下载验真（`BiliNote-Studio-0.7.0-windows-x64-setup.exe`，`84,287,308` 字节，SHA-256 `22a19f6d68aeef4c73d69937a3a6c38540d9af9c9e5b1838b2c7ecce6e6bbaf7`），详见 [0.7.0 发布说明](releases/0.7.0.md) 与 [0.7.0 验收记录](releases/0.7.0-validation.md)。
  - 本机受保护正式安装 `E:\AI-Tools\BiliNote` 当前运行基于合并提交 `f30a0d7` 构建的产物（功能与 `0.7.0` 一致、版本号标为 `0.6.2`，备份位于 `.BiliNote-dev\local-release-0.6.2-merge14`），未在本次公开文档发布期间被改动或重启。
- **`0.7.0` 核心改进（已公开发布）**：
  - **队列稳态与生成增强**：重启后中断任务恢复（并发预占锁 `app/jobs/manager.py`）、Groq 免费版限流排队（`rate_limit.py`）、本地 Whisper 默认 VAD/固定语言与标题提示词选项、下载/转写/分段细粒度进度、笔记自动命名与手动重命名弹窗。
  - **复习、混合检索与知识外带**：今日复习入口与每日待复习提醒（请求序号防过期覆盖）、关键词 + 可选独立索引语义检索融合与错误信息脱敏（`semantic_search.py`）、多 P 合集课程总览笔记（`collection_overview.py`）、Obsidian 库写入与本机回环 AnkiConnect 闪卡同步（`integrations.py`）。
  - **桌面运维、发布工程与代码健康**：运行状态页一键安装 FFmpeg（HTTPS/大小/SHA-256/Zip-Slip/临时配对原子替换与回滚）、`tauri-plugin-updater` 基础设施（`0.7.0` 标准未签名包暂保持发布页跳转模式）、后端 `app.enums` 统一与单文件隔离测试门禁、前端 ESLint 清零与 CI Windows 安装包/Draft Release 自动构建工作流，以及 14 个后端新增模块的 PyInstaller 隐藏导入补齐。
- **`0.6.2` 历史基线**：已完成 DPAPI 密钥跨机恢复闭环、`/library/search` 三档排序、两阶段前端工程化性能优化与 5 项界面交互精修，详见 [0.6.2 发布说明](releases/0.6.2.md) 与 [0.6.2 验收记录](releases/0.6.2-validation.md)。
- **`0.6.1` 已发布/已实装基线**：`e:\agy work\bilinote studio` 已完成 `0.6.1` 安全与工程底座三批整改闭环（详见 [审阅核实报告](audit/CODE_REVIEW_v0.6.0.md)）、公开 Windows x64 安装包构建与 `38484` 洁净运行时审计、GitHub `v0.6.1` 公开发布，以及本机正式版 `E:\AI-Tools\BiliNote` 无损实装与启动验真。
- **`0.6.1` 核心加固**：
  - **桌面受控模式会话鉴权与 CORS 收紧**：Tauri 启动 Sidecar 时用 OS CSPRNG 生成随机 64 hex 令牌并定向注入 `STUDIO_IPC_TOKEN`，后端 `StudioAuthMiddleware` 强制校验 `X-Studio-Token`（原生只读标签/SSE 限同源 query 兜底，写操作与整库备份严禁 query 令牌），桌面模式 CORS 收紧为 `tauri://localhost` / `https?://tauri.localhost`；前端全链路适配。
  - **数据可靠性与部署修正**：SQLite 统一开启 `WAL` + `busy_timeout=10000`；整库恢复前拦截活跃任务并 `dispose()` 连接池；Windows DPAPI 跨机解密失败优雅降级为 `api_key_decryption_failed: true`；`.env.example` 默认回环绑定；`Dockerfile.complete` 动态匹配 `$VERSION_CODENAME`；`MiniMediaPlayer` 交互态 `iframe` 防粘连。
  - **质量与发版门禁**：新增 `BillNote_frontend/tsconfig.studio.json`（覆盖 143 核心源文件）接入 `pnpm test:release`；新增 `tools/sync_version.py` 统一校验/同步 10 处应用版本号；`.github/workflows/checks.yml` 补齐版本号校验与 `rust-tauri` 编译单测门禁。
- **`0.6.0` 核心升级**：
  - **知识助手全面重构**（原「资料库助手」）：主路由 `/assistant`（保留 `/organizer` 重定向与 `/api/organizer/*`、`defaults.organizer` 兼容）；后端升级为统一 LangGraph 工具循环与 1A 安全模型（全库只读自主协作 + 写操作强确认/可撤销），新增 `library_search` 分层加权与 `list_library_overview`、`video_search`（含 B 站 `-412` 3A 外部搜索降级）、SSE 流式端点 `/messages/stream`、防注入 `candidate_id` 批量入队 `/enqueue-candidates` 与存为新笔记 `/save-note`；前端移除范围选择器与轮询，接入真实 SSE、懒加载 `AssistantMarkdown`、可点击来源卡、`VideoCandidatesCard`（2A 默认生成模型 + 队列实时进度）与 `PlanActionCard`（笔记直达 + `set_tags` 原/新标签对照）；
  - **体验打磨与工程底座**：首屏直载 JS 压降至 `889.4 KB / 1350 KB`；修复跨平台 CI `test:release` 与清理 `related_notes.py` 失效向量分支；悬浮播放器字幕四档合一热切换、关闭钮等距、8 向连续等比缩放原地落位与速开圆钮样式常驻；阅读页顶部续读悬窗定时收起贴顶小半圆、底部文末悬窗定时自动淡出；原文参照支持即时过滤与匹配跳转；图片查看器放宽缩小至 `25%`；设置页浅/深色、存储行、模型预设箭头及输入卡片边框统一精修。
- **版本字段现状**：`BillNote_frontend/package.json`、`BillNote_frontend/package-lock.json`（根包）、`BillNote_frontend/src-tauri/Cargo.toml`、`BillNote_frontend/src-tauri/Cargo.lock`（`app` 包）、`BillNote_frontend/src-tauri/tauri.conf.json`、`BillNote_frontend/src/pages/SettingPage/about.tsx`、`backend/app/services/system_maintenance.py`、`tools/build_editions.py` 共 10 处位点均已通过 `python tools/sync_version.py --check` 统一对齐为 `0.7.0`（本机正式版 `E:\AI-Tools\BiliNote` 当前运行基于 `f30a0d7` 构建的 `0.6.2` 标号产物）。
- **历史版本发布与验收记录**：见 [0.7.0 发布说明](releases/0.7.0.md)、[0.7.0 验收记录](releases/0.7.0-validation.md)、[0.6.2 发布说明](releases/0.6.2.md)、[0.6.2 验收记录](releases/0.6.2-validation.md)、[0.6.1 发布说明](releases/0.6.1.md)、[0.6.1 验收记录](releases/0.6.1-validation.md)、[0.6.0 发布说明](releases/0.6.0.md)、[0.6.0 验收记录](releases/0.6.0-validation.md)、[0.5.0 发布说明](releases/0.5.0.md)、[0.5.0 验收记录](releases/0.5.0-validation.md)、[0.4.2 发布说明](releases/0.4.2.md)、[0.4.1 发布说明](releases/0.4.1.md)、[0.4.0 修复隔离真实验收报告](0.4.0-fix-validation-2026-11-25/VALIDATION_REPORT.md) 及 `0.4.0` 分阶段验收报告（[4A](0.4.0-m4a-validation-2026-11-22/VALIDATION_REPORT.md) / [4B](0.4.0-m4b-validation-2026-11-22/VALIDATION_REPORT.md) / [4C+4D](0.4.0-m4cd-validation-2026-11-22/VALIDATION_REPORT.md)）。
- **本地回滚备份**：最新合并实装备份留存于 `.BiliNote-dev\local-release-0.6.2-merge14`（历史备份留存于 `.BiliNote-dev\local-release-0.6.2-fe-perf`、`.BiliNote-dev\local-release-0.6.2`、`.BiliNote-dev\local-release-0.6.1`、`.BiliNote-dev\local-release-0.6.0`、`.BiliNote-dev\local-release-0.4.2-fe-perf`、`.BiliNote-dev\local-release-0.4.2`、`.BiliNote-dev\local-release-0.4.1` 与 `.BiliNote-dev\local-release-0.4.0`）。

## 必须先读的文件

1. [AGENTS.md](../AGENTS.md)：开发权限、正式版保护、文案、预览收尾与真实调用授权。
2. [DEVELOPMENT.md](../DEVELOPMENT.md)：仓库结构与本地开发基础说明。
3. [代码与测试导航](AGENT_MAP.md)：按模块与任务查找前后端代码入口。
4. [UI/UX 设计规范](ui-design-guide.md)（同步镜像于 `.agent/rules/bilinote-ui-guide.md`）。
5. 需要运行时核对 [PREVIEW_STATUS.md](PREVIEW_STATUS.md)；涉及模型或生成时读 [REAL_FLOW_VALIDATION.md](REAL_FLOW_VALIDATION.md)。

## 正式环境与运行边界

- **受保护正式安装**：`E:\AI-Tools\BiliNote`（当前运行基于 `f30a0d7` 的桌面与后端产物、版本标号 `0.6.2`，默认 `8483` 端口且启用 `X-Studio-Token` 会话鉴权与 SQLite `WAL`，含真实数据库 `bili_note.db`、`data`、`note_results`、`uploads`、`WebView2` 等）绝对受保护，后续开发未经另行明确授权不得修改、停止、重启或覆盖。
- **其他外部保护目录**：`E:\AI-Tools\BiliNote-Learning-Preview`、`E:\AI-Tools\_Launchers`、`E:\AI-Tools\BiliNote-build`、`E:\codex\github仓库管理和发布` 与 `E:\codex\bilinote-backup-20261115`。
- **开发必须完全隔离**：不要直接运行未隔离的 `pnpm dev`、`backend/main.py` 或 Tauri 桌面端（默认指向 `8483` 正式端口）；开发或真实业务验收必须同时隔离前后端端口、`VITE_API_BASE_URL`、应用标识、数据库、笔记/截图/上传目录、缓存目录及浏览器 origin。

## 必须保留的核心契约

- **资料库整理**：遵循 [代理约束](../backend/ORGANIZER_AGENT.md)、[会话契约](../backend/ORGANIZER_SESSION_CONTRACT.md) 与 [保留/撤销契约](../backend/ORGANIZER_RETENTION_CONTRACT.md)。写操作必须先生成计划并由用户确认，禁止静默扩大只读权限或永久删除笔记。
- **阅读与存储**：保留 `records-v2` 分记录原子存储及 `--storage-maintenance` 维护回退模式；草稿、引用、附件与工作过程同最终正文分离。
- **生成与能力**：未知提交先核对请求身份；部分分段结果不冒充完整版本；仅保存恢复与重新生成分开。
