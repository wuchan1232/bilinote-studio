# 开发预览状态

## 当前活跃预览

- 当前无活跃开发预览（所有临时开发/验收预览服务均已精确停止并释放端口）。

## 已停止历史预览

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

- **正式安装**：`E:\AI-Tools\BiliNote` 当前运行 **`0.6.0`**（已于 2026-12-04 经用户明确授权通过 `.BiliNote-dev\local-release-0.6.0\deploy_helper.py` 原子实装完整 `0.6.0` 桌面端与后端：桌面端 `app.exe` / `BiliNoteStudio.exe` `14,558,208` 字节，SHA256 `73e6d7e525a17bb7005eb7c6fa818917fb80237c5ad272135696ced0daf88389`；后端 `BiliNoteBackend.exe` / `BiliNoteStudioBackend.exe` `33,869,801` 字节，SHA256 `e42f02b38208f4df16bf7f5cbe536ead86d7aaa66f57c313ccca213423a14ea9`，TOC 159 模块 100% 源自本仓且含 `app.services.video_search` 与 `pypdf 7.1.1`；默认 `127.0.0.1:8483`，双启动器零变动；已通过 `cua-driver` `launch_app` 在主桌面 `WinSta0\Default` 拉起 `Start-BiliNote-Studio.cmd`，主窗口 `BiliNote Studio` 与单实例 IPC 窗均可见）。已完成启动后全量验真：`GET /api/sys_health`（`backend/ffmpeg/db` 全部 `ok`）、`_internal/build-info.json` 与 `GET /api/system/check-update` 均为 `"0.6.0"`、全部 9 篇既有笔记与 8 个整理会话状态 100% 一致、1,357/1,357 受保护文件 SHA256 零变动、SQLite `PRAGMA integrity_check` 为 `ok`。
- **回滚备份**：
  - 本次 `0.4.2 → 0.6.0` 全量实装备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.6.0\backup`（及 `Rollback.ps1`）。
  - 历史 `0.4.2` 前端性能优化（T1~T6）桌面端备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.4.2-fe-perf\backup`（及 `Rollback.ps1`）。
  - 历史 `0.4.1 → 0.4.2` 全量实装备份与一键回滚脚本：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.4.2\backup`（及 `Rollback.ps1`、`note-repair-backup/`）。
  - 历史 `0.4.0 → 0.4.1` 与 `0.3.0 → 0.4.0` 实装备份留存：`e:\agy work\bilinote studio\.BiliNote-dev\local-release-0.4.1\backup` 与 `.BiliNote-dev\local-release-0.4.0\backup`。
- 后续开发未经另行明确授权仍不得修改、停止、重启或覆盖 `E:\AI-Tools\BiliNote`。
