# 开发预览状态

## 当前活跃预览

- 暂无活跃开发预览（所有预览服务已精确停止释放）。

## 已停止历史预览

- **`127.0.0.1:21483/ui-preview.html?tutorial=1`**（样例数据）与 **`127.0.0.1:3015`** + **`127.0.0.1:21500`** + **`127.0.0.1:21600`**（云端容器内的真实前端、真实后端和本机开源模型服务，临时数据目录）：教程步骤版的界面回归和真实流程抽查中途按维护者要求停下，已于 2026-12-27 按 PID 停止并确认端口无响应，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（`pnpm dev:warm`，样例数据）与 **`127.0.0.1:3015`** + **`127.0.0.1:21500`** + **`127.0.0.1:21600`**（云端容器内的真实前端、真实后端和本机开源模型服务，临时数据目录）：完成字幕翻译的界面回归和真实流程验收、并用 21483 截取教程笔记方案图后，已于 2026-12-27 按 PID 停止并确认端口无响应，不再可访问。记录见 [caption-translation-validation-2026-12-27](caption-translation-validation-2026-12-27/VALIDATION_REPORT.md)。

- **`127.0.0.1:21483/ui-preview.html`**（云端容器内的 `pnpm dev:warm`，样例数据，未启后端）与 **`127.0.0.1:21490`**（同一容器内托管预览构建产物，仅跑界面用例）：完成设置页合并和思维导图重做的回归后，已于 2026-12-27 按 PID 停止并确认端口无响应，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（云端容器内的 `pnpm dev:warm`，样例数据，未启后端）：完成阅读工具栏、目录和批次 C 的界面回归后，已于 2026-12-26 按 PID 停止并确认端口无响应，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（`pnpm dev:warm`，样例数据）与 **`127.0.0.1:3015`** + **`127.0.0.1:21500`**（云端容器内的隔离前端和真实后端，合成笔记，临时数据目录）：完成界面问题报告批次 B 的回归，以及批量归档、恢复、彻底删除的真实接口核对后，已于 2026-12-26 按 PID 停止并确认端口无响应，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（云端容器内的 `pnpm dev:warm`，样例数据，未启后端）：完成界面问题报告批次 A 的复现与回归后，已于 2026-12-26 按 PID 停止并确认端口无响应，不再可访问。

- **`127.0.0.1:21484/`**（`task-1424`，托管本轮 `0.10.1` 最新前端构建产物并反向代理隔离后端）与 **`127.0.0.1:39484`**（`task-1468`，隔离后端，克隆隔离数据目录 `.BiliNote-dev\live-verify-0101`，启用独立 `STUDIO_IPC_TOKEN` 与 `BILINOTE_CORS_MODE=desktop-debug`）：完成官方渠道锁定、DeepSeek 外部联网检索（`/v1/tools/search`）、DeepSeek 原生联网搜索（Anthropic 桥接 `max_uses=5` + 软上限容错修复）、本机系统语音与 DeepSeek 官方流式 WAV 语音合成（`0xFFFFFFFF` 流式头修复）、DeepSeek 官方语音转写（`/v1/tools/asr`）、扩展配对与 MCP 接口及浏览器全页面实景核验后，已于 2026-12-16 按任务 ID 精确停止，确认 `21484` / `39484` 端口监听归零并清理临时隔离数据目录，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（`task-1031`，纯前端隔离热预览 `pnpm dev:warm`，独立缓存 `.cache/warm-preview`，未启后端、未触碰正式版 `8483`）：完成「新建笔记」一体化单框与零位移重构、设置页子项级关键词搜索与跳转定位、知识助手中性引导语、无白边纯色选中块微调及 Codex 审查修复验收后，已于 2026-12-16 按任务 ID 精确停止并确认 `21483` 端口监听归零，不再可访问。

- **`127.0.0.1:21484/`**（`task-464` / `task-490`，托管本次同批 `0.10.1` 正式前端静态产物）与 **`127.0.0.1:38484`**（同批 `0.10.1` 冻结 `BiliNoteBackend.exe`，隔离数据目录 `.BiliNote-dev\v0101-e2e-data`）：完成 `0.10.1` 全链路真实验收（浏览器扩展 CORS + PNA 配对/查重/提交、YouTube 19 秒公开视频 `youtube_downloader` 下载 + 字幕 + `gemini-4-hydrogen` 真实模型结构化生成与落盘、封面代理 `HTTP 200`、阅读页与设置页全部模块实景核验及手机伴侣 404 下线确认）后，已于 2026-12-16 精确停止并清理临时数据目录，确认 `21484`/`38484` 端口监听归零，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（`task-122`，PID `17868`，纯前端隔离热预览 `pnpm dev:warm`，独立缓存 `.cache/warm-preview`，未启后端、未触碰正式版 `8483`）：完成阅读页来源栏与设置页重构前端预览后，已于 2026-12-16 按任务 ID 精确停止并确认 `21483` 端口监听归零，不再可访问。

- **`127.0.0.1:21495/`**（`task-909`）、**`127.0.0.1:19495`**（`task-908`）与 **`127.0.0.1:38495/mobile.html`**：`0.10.0` 交互预览验收完成后已于 2026-12-14 按任务 ID 精确停止并确认 `19495` / `21495` / `38495` 端口监听归零，不再可访问。

- **`127.0.0.1:21495/`**（`task-826`，PID `6332`，隔离前端，直连 `http://127.0.0.1:19495/api`，`VITE_APP_VERSION=0.10.0-preview`、`VITE_BILINOTE_EDITION=full`、`VITE_BILINOTE_DISTRIBUTION=installer`）、**`127.0.0.1:19495`**（`task-823`，PID `19468`，隔离后端，预置样例数据目录 `.BiliNote-dev\v010-user-preview\data`）与 **`127.0.0.1:38495/mobile.html`**（由后端 `19495` 托管的独立手机伴侣）：完成浏览器与接口实景冒烟（3 篇结构化/总览样例笔记、7 项概念反链、5 张 FSRS/图像遮挡闪卡与 2 条本机 `System.Speech` WAV 听学音频）后，已于 2026-12-13 按任务 ID 精确停止并确认 `19495` / `21495` / `38495` 端口监听归零，不再可访问；临时启动脚本与预置样例数据目录 `.BiliNote-dev\v010-user-preview\` 暂保留以便后续复核快速拉起。

- **`127.0.0.1:39486` + `127.0.0.1:39492`**（`v0.10.0` 隔离端到端验收后端与独立手机伴侣监听服务，临时数据目录自动清理，启用 `BILINOTE_INSTALLER=1`、随机 `STUDIO_IPC_TOKEN` 与 `BILINOTE_CORS_MODE=desktop`）：完成模块 6（关键帧信息密度筛选与勘误清洗/提示词注入）、模块 7（SQLite 跨笔记概念倒排、编辑实时重建、`?t=` 跨集锚点清洗与检索）、以及模块 8（Windows 本机 `System.Speech` 实际 WAV 合成、HTTP 200/206 Range 音频流、`Cache-Control: no-store`、以及伴侣只读放行与查询令牌/写配置生成删除 403 阻断）全链路实测后，已于 2026-12-13 精确停止并确认 `39486` 与 `39492` 端口监听归零，不再可访问。

- **`127.0.0.1:39485` + `127.0.0.1:39491`**（`v0.9.0` 隔离端到端验收后端与独立手机伴侣监听服务，临时数据目录自动清理，启用 `BILINOTE_INSTALLER=1`、随机 `STUDIO_IPC_TOKEN` 与 `BILINOTE_CORS_MODE=desktop`）：完成图像遮挡制卡、FSRS v5 评分调度、本地标准输入输出 MCP 服务 5 工具协议与默认禁入队校验、以及独立手机伴侣端口 `mobile.html` 静态壳/白名单字段投影/敏感路由 403/令牌热轮换与关闭释口全链路验证后，已于 2026-12-13 精确停止并确认 `39485` 与 `39491` 端口监听归零，不再可访问。

- **`127.0.0.1:39484`**（`v0.8.0` 隔离端到端验收后端，临时数据目录 `tempfile` 自动清理，启用 `BILINOTE_INSTALLER=1`、随机 `STUDIO_IPC_TOKEN` 与 `BILINOTE_CORS_MODE=desktop`）：完成结构化笔记编辑/单槽位覆写/409 乐观锁/全文检索命中/AI 原版恢复及浏览器扩展动态热生效 CORS、最小接口白名单、URL 查重与令牌轮换全链路实测后，已于 2026-12-13 精确停止并确认 `39484` 端口监听归零且临时目录已清理，不再可访问。

- **`127.0.0.1:21494/`**（`task-154`，PID `39364`，隔离前端，直连 `http://127.0.0.1:19494/api`，`VITE_APP_VERSION=0.6.2`、`VITE_BILINOTE_EDITION=full`、`VITE_BILINOTE_DISTRIBUTION=installer`）与 **`127.0.0.1:19494`**（`task-179`，PID `38416`，隔离后端，临时数据目录 `.BiliNote-dev\fe-perf-preview`）：两阶段前端工程化优化、5 项 UI/交互修复与 `dot` 3 轮交叉审查签收（`bilinote-studio-dot-review-20261208072912-ee3d`）完成后，已于 2026-12-08 核实无在途任务并按任务 ID 精确停止，确认 `19494`/`21494` 端口释放且临时目录 `.BiliNote-dev\fe-perf-preview` 已清理，不再可访问。

- **`127.0.0.1:21493/`**（`task-730`，PID `37280`，隔离前端，直连 `http://127.0.0.1:19493/api`，`VITE_APP_VERSION=0.6.2`）与 **`127.0.0.1:19493`**（`task-729`，PID `39812`，隔离后端，临时数据目录 `.BiliNote-dev\v062-user-preview`）：`0.6.2` 用户体验预览结束后，已于 2026-12-07 精确停止并确认 `19493`/`21493` 监听端口释放及临时目录清理，不再可访问。

- **`127.0.0.1:21492/`**（`task-298`，隔离前端，直连 `http://127.0.0.1:19492/api`，`VITE_APP_VERSION=0.6.2`、`VITE_BILINOTE_EDITION=full`、`VITE_BILINOTE_DISTRIBUTION=installer`）与 **`127.0.0.1:19492`**（`task-297` / `task-329` / `task-339` / `task-367` / `task-391` / `task-421`，隔离后端，临时数据目录 `.BiliNote-dev\v062-validation`）：`0.6.2` 隔离环境端到端验收（DPAPI 跨机密文故障注入与真 Key 恢复、双入口相关性排序/去重/键盘与 IME 保护、本地公开文档真实 LLM 生成与重启持久化验真）完成后，已于 2026-12-07 确认队列 `active_count: 0`、SQLite `PRAGMA integrity_check == "ok"` 并按精确任务 ID 停止释放，复核 `19492`/`21492` 端口空闲且临时数据目录 `.BiliNote-dev\v062-validation` 已清理，不再可访问；脱敏验收证据见 `docs/releases/0.6.2-validation.md`。

- **`127.0.0.1:21489/`**（`task-882`，PID `29784`，隔离前端，直连 `http://127.0.0.1:19489/api`，`VITE_APP_VERSION=0.6.0`、`VITE_BILINOTE_DISTRIBUTION=installer`）与 **`127.0.0.1:19489`**（`task-881`，PID `8780`，隔离后端，临时数据目录 `.BiliNote-dev\v060-user-preview`）：`0.6.0` 用户人工体验与 5 批 UI 工艺精修完成后，已于 2026-12-04 确认 `active_count: 0` 并按精确任务 ID 停止释放，核实 `19489`/`21489` 端口空闲且临时预览目录已清理，不再可访问。

- **`127.0.0.1:21488/`**（`task-654`，隔离前端，直连 `http://127.0.0.1:19488/api`，`VITE_APP_EDITION=studio-installer`）与 **`127.0.0.1:19488`**（`task-653`，隔离后端，临时数据目录 `.BiliNote-dev\v060-validation-20261204`）：`0.6.0` Milestone 6E 全链路 5 场景端到端真实验收完成后，已于 2026-12-04 确认无在途任务并按任务 ID 精确停止释放，核实 `19488`/`21488` 端口空闲并清理临时数据目录，不再可访问；脱敏验收证据见 `docs/releases/0.6.0-validation.md`。

- **`127.0.0.1:21483/ui-preview.html`**（`task-294`，纯前端模拟预览 `pnpm dev:warm`，未启后端、未触碰正式版 `8483`）：`0.6.0` Milestone 6C 设置页浅/深色及 `12/14/16px` 多字号实景截图核验完成后，已于 2026-12-04 按任务 ID 精确停止释放，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（`task-383`，纯前端模拟预览 `pnpm dev:warm`，未启后端、未触碰正式版 `8483`）：用户人工体验验收 `0.4.2` 前端性能与交互优化（T1~T6）完成后，已于 2026-12-01 按任务 ID 停止释放，不再可访问。

- **`127.0.0.1:21483/ui-preview.html`**（`task-360`，纯前端模拟预览 `pnpm dev:warm`，未启后端、未触碰正式版 `8483`）：`0.4.2` 前端性能与交互优化（T6）探针实测完成后，已于 2026-12-01 按任务 ID 停止释放并核对 `21483` 端口空闲，不再可访问。
- **`127.0.0.1:21483/ui-preview.html`**（`task-82`，纯前端模拟预览 `pnpm dev:warm`，未启后端、未触碰正式版 `8483`）：`0.4.2` 前端性能与交互优化（T1~T5）探针实测完成后，已于 2026-12-01 核对进程归属并停止释放，不再可访问。
- **`127.0.0.1:21487/`**（`task-59`，PID `22660`；原 `task-46` PID `2324` 因 API 前缀调整已先期停止）：`0.4.0` 修复隔离真实验收前端（直连 `http://127.0.0.1:19487/api`），已于 2026-11-25 核对进程归属后精确停止，不再可访问；验收记录见 `docs/0.4.0-fix-validation-2026-11-25/VALIDATION_REPORT.md`。
- **`127.0.0.1:19487`**（`task-49`，PID `33960`）：`0.4.0` 修复隔离真实验收后端（数据目录 `.BiliNote-dev\v040-fix-validation-20261125`），已于 2026-11-25 核对无在途任务及进程归属后精确停止，不再可访问。
- **`127.0.0.1:21486/`**（`task-681`）：`0.4.0` Milestone 4C+4D 隔离验收前端（直连 `19486`），已于 2026-11-22 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:19486`**（`task-680` / `task-693`）：`0.4.0` Milestone 4C+4D 隔离验收后端（数据目录 `.BiliNote-dev\m4cd-validation-data`），已于 2026-11-22 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:21485/`**（`task-377`，PID `32608`）：`0.4.0` Milestone 4B 隔离验收前端（直连 `19485`），已于 2026-11-22 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:19485`**（`task-376` / `task-396`，PID `8168` / `484`）：`0.4.0` Milestone 4B 隔离验收后端（数据目录 `.BiliNote-dev\m4b-validation-data`），已于 2026-11-22 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:21484/`**（`task-211`，PID `36048`）：`0.4.0` Milestone 4A 隔离验收前端（直连 `19484`），已于 2026-11-22 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:19484`**（`task-210` / `task-244`，PID `17576` / `37124`）：`0.4.0` Milestone 4A 隔离验收后端（数据目录 `.BiliNote-dev\m4a-validation-data`），已于 2026-11-22 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:21483/ui-preview.html`**（`task-769`，PID `34180`）：`0.3.0` Phase 4 与悬浮播放器深浅双模全量验收完成，已于 2026-11-21 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:19483`**（`task-726`，PID `38412`）：`0.3.0` 隔离后端验收服务，已于 2026-11-21 按任务 ID 精确停止，不再可访问。
- **`127.0.0.1:21483/ui-preview.html`**（`task-257`，PID `11896`）：Phase 1~3 热预览服务，已停止并由 `task-769` 替代。
- **`127.0.0.1:19483`**（`task-545`，PID `30440`）：Phase 3 隔离后端服务，已停止并由 `task-726` 替代。
- **`127.0.0.1:21483/ui-preview.html`**（`task-381`，PID `37504`）：`0.3.0` 规划前置 UI 精修隔离预览，已停止释放。
- **`127.0.0.1:21483/ui-preview.html`**（`task-156`，原 `task-106`）：历史细节优化隔离预览，已停止释放。
- **`127.0.0.1:21484/ui-preview.html`**（`task-702`）：`0.2.0` 交互动效预览，已停止释放。

## 正式安装环境

- **当前正式安装**：`E:\AI-Tools\BiliNote` 当前运行 **`0.6.2`**（2026-12-08 经用户明确授权通过 `.BiliNote-dev\local-release-0.6.2-fe-perf\deploy_frontend_update.py` 原子热更新最新桌面端：`app.exe` / `BiliNoteStudio.exe` `14,570,496` 字节，SHA-256 `205045e0f2c477c0f5836a55e792e2b0e2686bd0bad93629e884d630daafd216`；延续 2026-12-07 已验真 `0.6.2` 后端 `BiliNoteBackend.exe` / `BiliNoteStudioBackend.exe` `33,876,476` 字节，SHA-256 `bfaea5a0f08f86b79a09eccb9c75807179ea7df82cb1f1205327bdc10130ea2f`，`pypdf_bundled: true`；默认 `127.0.0.1:8483`，启用 `X-Studio-Token` 会话鉴权与 SQLite `WAL`；已通过 `cua-driver` 在主桌面后台拉起 `Start-BiliNote-Studio.cmd`，PID `29300`，全量启动验真 `success: true`，详见 [0.6.2 验收记录](releases/0.6.2-validation.md)）。**同日已构建 `v0.6.2` 公开 Windows x64 安装包（`79,598,491` 字节）并完成 `38484` 洁净运行时审计与 GitHub 推送发布。**
- **历史正式实装归档**：
  - `0.6.1`（2026-12-06 经用户明确授权无损原子实装：桌面端 `14,552,064` 字节，SHA-256 `f526098c390df02d73f2118e65eadc08e20b7c93c12719e5f6a8bbf3c0e09776`；后端 `33,875,982` 字节，SHA-256 `50aa6b1d5b85fab8ec0f66f7f11852608b5c1931883c6229377417bf0acdbd1e`；完整细目见 [0.6.1 验收记录](releases/0.6.1-validation.md)；后已热更新至 `0.6.2`）。
  - `0.6.0`（2026-12-04 经用户明确授权通过 `.BiliNote-dev\local-release-0.6.0\deploy_helper.py` 原子实装：桌面端 `app.exe` / `BiliNoteStudio.exe` `14,558,208` 字节，SHA256 `73e6d7e525a17bb7005eb7c6fa818917fb80237c5ad272135696ced0daf88389`；后端 `BiliNoteBackend.exe` / `BiliNoteStudioBackend.exe` `33,869,801` 字节，SHA256 `e42f02b38208f4df16bf7f5cbe536ead86d7aaa66f57c313ccca213423a14ea9`，TOC 159 模块 100% 源自本仓且含 `app.services.video_search` 与 `pypdf 7.1.1`；后已升级至 `0.6.1`）。
- **回滚备份**：
  - 最新 `0.6.2` 前端工程化与 UI 精修桌面端热更新备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.6.2-fe-perf\backup`（及 `Rollback.ps1`）。
  - `0.6.1 → 0.6.2` 全量实装备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.6.2\backup`（及 `Rollback.ps1`）。
  - 历史 `0.6.0 → 0.6.1` 全量实装备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.6.1\backup`（及 `Rollback.ps1`）。
  - 历史 `0.4.2 → 0.6.0` 全量实装备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.6.0\backup`（及 `Rollback.ps1`）。
  - 历史 `0.4.2` 前端性能优化（T1~T6）桌面端备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.4.2-fe-perf\backup`（及 `Rollback.ps1`）。
  - 历史 `0.4.1 → 0.4.2` 全量实装备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.4.2\backup`（及 `Rollback.ps1`、`note-repair-backup/`）。
  - 历史 `0.4.0 → 0.4.1` 与 `0.3.0 → 0.4.0` 实装备份留存：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.4.1\backup` 与 `.BiliNote-dev\local-release-0.4.0\backup`。
- 后续开发未经另行明确授权仍不得修改、停止、重启或覆盖 `E:\AI-Tools\BiliNote`。
