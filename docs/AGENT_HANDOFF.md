# BiliNote Studio：Agent 接手说明

整理日期：2026-12-04（America/Los_Angeles）。

## 当前仓库状态与版本口径

- **主开发工作区与发布/实装状态**：`e:\agy work\bilinote studio` 已完成 **`0.6.0`** 全 5 里程碑开发、隔离环境 5 场景端到端真实验收、5 批预览期 UI 工艺精修、Windows x64 安装包重构与 `38484` 洁净运行时审计、GitHub `v0.6.0` 公开发布，以及本机正式版 `E:\AI-Tools\BiliNote` 原子实装与主桌面启动全量验真。
- **`0.6.0` 核心升级**：
  - **知识助手全面重构**（原「资料库助手」）：主路由 `/assistant`（保留 `/organizer` 重定向与 `/api/organizer/*`、`defaults.organizer` 兼容）；后端升级为统一 LangGraph 工具循环与 1A 安全模型（全库只读自主协作 + 写操作强确认/可撤销），新增 `library_search` 分层加权与 `list_library_overview`、`video_search`（含 B 站 `-412` 3A 外部搜索降级）、SSE 流式端点 `/messages/stream`、防注入 `candidate_id` 批量入队 `/enqueue-candidates` 与存为新笔记 `/save-note`；前端移除范围选择器与轮询，接入真实 SSE、懒加载 `AssistantMarkdown`、可点击来源卡、`VideoCandidatesCard`（2A 默认生成模型 + 队列实时进度）与 `PlanActionCard`（笔记直达 + `set_tags` 原/新标签对照）；
  - **体验打磨与工程底座**：首屏直载 JS 压降至 `889.4 KB / 1350 KB`；修复跨平台 CI `test:release` 与清理 `related_notes.py` 失效向量分支；悬浮播放器字幕四档合一热切换、关闭钮等距、8 向连续等比缩放原地落位与速开圆钮样式常驻；阅读页顶部续读悬窗定时收起贴顶小半圆、底部文末悬窗定时自动淡出；原文参照支持即时过滤与匹配跳转；图片查看器放宽缩小至 `25%`；设置页浅/深色、存储行、模型预设箭头及输入卡片边框统一精修。
- **版本字段现状**：`BillNote_frontend/package.json`、`BillNote_frontend/package-lock.json`（根包）、`BillNote_frontend/src-tauri/Cargo.toml`、`BillNote_frontend/src-tauri/Cargo.lock`（`app` 包）、`BillNote_frontend/src-tauri/tauri.conf.json`、`BillNote_frontend/src/pages/SettingPage/about.tsx`、`backend/app/services/system_maintenance.py`、`tools/build_editions.py` 均已统一对齐为 `0.6.0`。
- **历史版本发布与验收记录**：见 [0.6.0 发布说明](releases/0.6.0.md)、[0.6.0 验收记录](releases/0.6.0-validation.md)、[0.5.0 发布说明](releases/0.5.0.md)、[0.5.0 验收记录](releases/0.5.0-validation.md)、[0.4.2 发布说明](releases/0.4.2.md)、[0.4.1 发布说明](releases/0.4.1.md)、[0.4.0 修复隔离真实验收报告](0.4.0-fix-validation-2026-11-25/VALIDATION_REPORT.md) 及 `0.4.0` 分阶段验收报告（[4A](0.4.0-m4a-validation-2026-11-22/VALIDATION_REPORT.md) / [4B](0.4.0-m4b-validation-2026-11-22/VALIDATION_REPORT.md) / [4C+4D](0.4.0-m4cd-validation-2026-11-22/VALIDATION_REPORT.md)）。
- **本地回滚备份**：最新 `0.4.2 → 0.6.0` 全量实装备份与一键回滚脚本留存于 `.BiliNote-dev\local-release-0.6.0`（历史备份留存于 `.BiliNote-dev\local-release-0.4.2-fe-perf`、`.BiliNote-dev\local-release-0.4.2`、`.BiliNote-dev\local-release-0.4.1` 与 `.BiliNote-dev\local-release-0.4.0`）。

## 必须先读的文件

1. [AGENTS.md](../AGENTS.md)：开发权限、正式版保护、文案、预览收尾与真实调用授权。
2. [DEVELOPMENT.md](../DEVELOPMENT.md)：仓库结构与本地开发基础说明。
3. [代码与测试导航](AGENT_MAP.md)：按模块与任务查找前后端代码入口。
4. [UI/UX 设计规范](ui-design-guide.md)（同步镜像于 `.agent/rules/bilinote-ui-guide.md`）。
5. 需要运行时核对 [PREVIEW_STATUS.md](PREVIEW_STATUS.md)；涉及模型或生成时读 [REAL_FLOW_VALIDATION.md](REAL_FLOW_VALIDATION.md)。

## 正式环境与运行边界

- **受保护正式安装**：`E:\AI-Tools\BiliNote`（当前运行桌面 `0.6.0` + 后端 `0.6.0`，默认 `8483` 端口，含真实数据库 `bili_note.db`、`data`、`note_results`、`uploads`、`WebView2` 等）绝对受保护，后续开发未经另行明确授权不得修改、停止、重启或覆盖。
- **其他外部保护目录**：`E:\AI-Tools\BiliNote-Learning-Preview`、`E:\AI-Tools\_Launchers`、`E:\AI-Tools\BiliNote-build`、`E:\codex\github仓库管理和发布` 与 `E:\codex\bilinote-backup-20261115`。
- **开发必须完全隔离**：不要直接运行未隔离的 `pnpm dev`、`backend/main.py` 或 Tauri 桌面端（默认指向 `8483` 正式端口）；开发或真实业务验收必须同时隔离前后端端口、`VITE_API_BASE_URL`、应用标识、数据库、笔记/截图/上传目录、缓存目录及浏览器 origin。

## 必须保留的核心契约

- **资料库整理**：遵循 [代理约束](../backend/ORGANIZER_AGENT.md)、[会话契约](../backend/ORGANIZER_SESSION_CONTRACT.md) 与 [保留/撤销契约](../backend/ORGANIZER_RETENTION_CONTRACT.md)。写操作必须先生成计划并由用户确认，禁止静默扩大只读权限或永久删除笔记。
- **阅读与存储**：保留 `records-v2` 分记录原子存储及 `--storage-maintenance` 维护回退模式；草稿、引用、附件与工作过程同最终正文分离。
- **生成与能力**：未知提交先核对请求身份；部分分段结果不冒充完整版本；仅保存恢复与重新生成分开。
