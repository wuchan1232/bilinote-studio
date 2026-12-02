# BiliNote Studio：Agent 接手说明

整理日期：2026-12-02（America/Los_Angeles）。

## 当前仓库状态与版本口径

- **主开发工作区与公开发行版**：`e:\agy work\bilinote studio` 当前已定版并公开发布 **`0.5.0`**（在 `0.4.2` 基础上完成 T1~T6 全套前端渲染性能、三栏宽度冻结、毛玻璃合成层瘦身、悬浮播放器贴底锚定与微交互/减动效打磨）；本机正式版 `E:\AI-Tools\BiliNote` 当前运行含 T1~T6 热更新的 `0.4.2` 桌面端 + `0.4.2` 后端，本次公开打包未改动或重启正式版。
- **`0.5.0` 核心升级**：
  - 隔离 `playbackClockStore` 与懒加载 `SelectionAnnotationDialog`，播放与批注打字期间阅读正文树 0 次重渲染；
  - 拆分并记忆化 `NoteSection` / `HoverBubble` / `AnnotationPopover` / `MorphingQuizCapsule`，悬停切换批注点 0 次重渲染；
  - 新增 `freezeReaderWidth` 并在侧栏/目录/AI 助手/原文参照过渡期间冻结正文宽度（长笔记 Layout 耗时降至 `0.40–2.50 ms`、锚点漂移 `0 px`），懒加载 `RelatedNotesSection`；
  - `.reading-block-pick` 按需启用 `backdrop-filter`（常驻毛玻璃层数 `43 → 9`），`MiniMediaPlayer` 缩放保持贴底锚定，批注悬停与段落勾选加入 `135ms` 防抖并补全其余 12 个样式文件的 `reduced-motion` 守卫。
- **版本字段现状**：`BillNote_frontend/package.json`、`BillNote_frontend/package-lock.json`（根包）、`BillNote_frontend/src-tauri/Cargo.toml`、`BillNote_frontend/src-tauri/Cargo.lock`（`app` 包）、`BillNote_frontend/src-tauri/tauri.conf.json`、`BillNote_frontend/src/pages/SettingPage/about.tsx`、`backend/app/services/system_maintenance.py`、`tools/build_editions.py` 均已统一对齐为 `0.5.0`。
- **历史版本发布与验收记录**：见 [0.5.0 发布说明](releases/0.5.0.md)、[0.5.0 验收记录](releases/0.5.0-validation.md)、[0.4.2 发布说明](releases/0.4.2.md)、[0.4.1 发布说明](releases/0.4.1.md)、[0.4.0 修复隔离真实验收报告](0.4.0-fix-validation-2026-11-25/VALIDATION_REPORT.md) 及 `0.4.0` 分阶段验收报告（[4A](0.4.0-m4a-validation-2026-11-22/VALIDATION_REPORT.md) / [4B](0.4.0-m4b-validation-2026-11-22/VALIDATION_REPORT.md) / [4C+4D](0.4.0-m4cd-validation-2026-11-22/VALIDATION_REPORT.md)）。
- **本地回滚备份**：历史实装备份留存于 `.BiliNote-dev\local-release-0.4.2-fe-perf`、`.BiliNote-dev\local-release-0.4.2`、`.BiliNote-dev\local-release-0.4.1` 与 `.BiliNote-dev\local-release-0.4.0`。

## 必须先读的文件

1. [AGENTS.md](../AGENTS.md)：开发权限、正式版保护、文案、预览收尾与真实调用授权。
2. [DEVELOPMENT.md](../DEVELOPMENT.md)：仓库结构与本地开发基础说明。
3. [代码与测试导航](AGENT_MAP.md)：按模块与任务查找前后端代码入口。
4. [UI/UX 设计规范](ui-design-guide.md)（同步镜像于 `.agent/rules/bilinote-ui-guide.md`）。
5. 需要运行时核对 [PREVIEW_STATUS.md](PREVIEW_STATUS.md)；涉及模型或生成时读 [REAL_FLOW_VALIDATION.md](REAL_FLOW_VALIDATION.md)。

## 正式环境与运行边界

- **受保护正式安装**：`E:\AI-Tools\BiliNote`（当前运行桌面 `0.4.2` + 后端 `0.4.2`，默认 `8483` 端口，含真实数据库 `bili_note.db`、`data`、`note_results`、`uploads`、`WebView2` 等）绝对受保护，后续开发未经另行明确授权不得修改、停止、重启或覆盖。
- **其他外部保护目录**：`E:\AI-Tools\BiliNote-Learning-Preview`、`E:\AI-Tools\_Launchers`、`E:\AI-Tools\BiliNote-build`、`E:\codex\github仓库管理和发布` 与 `E:\codex\bilinote-backup-20261115`。
- **开发必须完全隔离**：不要直接运行未隔离的 `pnpm dev`、`backend/main.py` 或 Tauri 桌面端（默认指向 `8483` 正式端口）；开发或真实业务验收必须同时隔离前后端端口、`VITE_API_BASE_URL`、应用标识、数据库、笔记/截图/上传目录、缓存目录及浏览器 origin。

## 必须保留的核心契约

- **资料库整理**：遵循 [代理约束](../backend/ORGANIZER_AGENT.md)、[会话契约](../backend/ORGANIZER_SESSION_CONTRACT.md) 与 [保留/撤销契约](../backend/ORGANIZER_RETENTION_CONTRACT.md)。写操作必须先生成计划并由用户确认，禁止静默扩大只读权限或永久删除笔记。
- **阅读与存储**：保留 `records-v2` 分记录原子存储及 `--storage-maintenance` 维护回退模式；草稿、引用、附件与工作过程同最终正文分离。
- **生成与能力**：未知提交先核对请求身份；部分分段结果不冒充完整版本；仅保存恢复与重新生成分开。
