# 优化排查待办（2026-12-25）

基线 `9a6c9dc`（1.0.1）。由分区排查得出，合入前仍需按条重新核实。
数据来自 Linux 容器中的模拟笔记库，未在 Windows、真实模型或真实视频站点上运行。S/M/L 为改动量。
涉及安全细节的条目不写入本公开仓库。

## 接手说明

- **进度**：1–30、32、33、35–42 已完成并移出本表，提交信息中标有编号。31、34 和第五节须先由维护者确认方案；43 是核对 20 时按代码发现的，可直接做。
- **起点**：上述改动在分支 `claude/clever-franklin-d12ic0`；若它已合并，则从 `main` 开始。
- **发布前**：桌面端改动（25）只在 Linux 上交叉编译并用 Wine 模拟验证，需在 Windows 上构建并启动一次安装包；Docker 镜像（30）未实际构建；真实模型、B 站与必剪未调用。
- **做法**：一条一个提交，提交信息写明编号。先核对当前代码（行号可能已偏移），先写一个在旧代码上会失败的测试，再改。不顺带重构。完成后删除本表对应行，保留其余编号。
- **边界**：遵守 `AGENTS.md`（其中的版本号已过时，权限边界仍有效）。不使用 8483、38484 端口，数据目录与正式版分开。密钥、Cookie、笔记、数据库不入库；发现安全问题直接告诉维护者，不写进本仓库。
- **后端测试**：在 `backend/` 下运行 `python tools/run_tests_isolated.py`，应为零失败。环境设有 `HTTP_PROXY` 等代理变量时先取消，否则 `test_media_io`、`test_deepseek_suite` 会误报失败。
- **前端测试**：在 `BillNote_frontend/` 下运行 `pnpm typecheck:studio`、`pnpm build`，再逐个运行 `scripts/check-*.mjs`（包体积检查需要先构建）。

## 剩余条目

| # | 问题 | 位置 | 量 |
| --- | --- | --- | --- |
| 31 | `GET /notes` 返回全部正文与字幕：300 篇约 62.5 MB，超过前端 10 秒超时，且每个任务完成后重取 | 需要可选的摘要模式，存储、`taskStore`、阅读页一起改；摘要不得进入 `/notes/import` | L |
| 34 | 复习、相关笔记、概念反链、检索每次重新解析全库 | 建议按 `(mtime_ns, size, inode)` 缓存小摘要，仅缓存 3 秒前写入的文件 | M–L |
| 43 | 保存正文后，目录书签消失（书签按版本号存储） | `ReadingOutlineRail.tsx:79` | S |

## 五、需要维护者决定

- 桌面端开启 MCP 后，`enqueue_video_note` 仍被 403 拒绝（`mcp_server.py:256` 生成的配置没有会话令牌）：是否为该接口单独发放受限令牌。
- 安装包内的 chromadb 缺少 `onnxruntime`，无法建索引：移除（约小 19 MB）或补齐（约大 9 MB）。
- 安装包中其他用不到的依赖（与上一项合计估计 25–28 MB），需在 Windows 上构建验证。
- `tools/deploy_studio_release.py` 等 4 个脚本依赖仓库中不存在的 `deploy_local_release.py`。
- `backend/build.bat`、`build.sh` 会覆盖并删除 `backend/.env`。
- 前端约 1.2 MB 未引用图片、约 2.1 MB 未引用源文件；`backend/app/enmus` 兼容层。
- `AGENTS.md`、`docs/AGENT_HANDOFF.md`、`docs/AGENT_STATE.json` 仍描述 0.6.2 / 0.7.0，其中本机路径与安装版本只有维护者能确认。
