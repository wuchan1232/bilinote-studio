# 优化排查待办（2026-12-25）

基线 `9a6c9dc`（1.0.1）。由分区排查得出；除注明外均有复现或实测，但合入前仍需按条重新核实。
数据来自 Linux 容器中的模拟笔记库，未在 Windows、真实模型或真实视频站点上运行。S/M/L 为改动量。
涉及安全细节的条目不写入本公开仓库。

## 一、可能丢数据或丢内容

| 问题 | 位置 | 量 |
| --- | --- | --- |
| YouTube 字幕存成对象文本、时间全为 0；重新生成会复用坏缓存 | `downloaders/youtube_subtitle.py:80`、`services/note.py` 的 `_read_transcript_cache` | S |
| 长笔记 JSON 需要修复时只送前 18000 字，后半章节丢失仍显示成功 | `gpt/universal_gpt.py:750` | S |
| 重命名或翻译字幕后，下一次编辑收到误报的 409，文字被丢弃；其他笔记生成完成会关闭正在编辑的框 | `note_storage.set_note_title` 未返回 `updated_at`；`MarkdownViewer.tsx:825`、`StructuredNoteReader.tsx:259` | S–M |
| 生成途中做的备份，恢复后同一笔记出现两个目录 | `services/system_maintenance.py` 恢复流程 | M |
| 恢复遇到损坏的数据库时，笔记已先被覆盖 | 同上 | S |
| 备份超过 512 MB 无法恢复，包括应用自己导出的 | 同上 | M |
| 保存时目录改名失败一次，本次付费结果无法恢复 | `note_storage.save_task` | S |
| 永久删除后又从备份恢复的笔记不能重新生成 | 墓碑未清理 | S |

## 二、重复付费或无法生成

| 问题 | 位置 | 量 |
| --- | --- | --- |
| 总结完成后，截图、命名、翻译、保存任一步失败或应用重启，重试会重新付费 | `gpt/universal_gpt.py:1100`（检查点过早清除） | M |
| openai-responses 协议保留 SDK 隐藏重试：503 实发 9 次，记录为 3 次 | `gpt/universal_gpt.py:105` | S |
| Anthropic 拒绝 temperature 后的兼容重试不生效（按官方文档推断，未实测） | `gpt/universal_gpt.py:401` | S |
| Anthropic 自动输出上限 4096，长笔记被拆成多次请求 | `services/protocol_clients.py:226` | S |
| 批量任务未登记为活跃：笔记页无法取消，且可重复提交付费 | `domains/ingestion/collection.py:200` | S |
| 结构化升级超时会发 3 次；取消后仍会保存结果 | `services/note_upgrade.py:98`、`jobs/recovery.py:117` | S |
| 字幕翻译一批失败，已付费的其他批次全部作废 | `services/transcript_translator.py:222` | M |

## 三、影响日常使用

| 问题 | 位置 | 量 |
| --- | --- | --- |
| 每打开一篇笔记都把全文写入 localStorage，约一两百篇后写满：无法新建笔记，最坏启动白屏 | `utils/noteEditHistory.ts:101`；另需存储异常兜底与根错误边界 | S |
| 本地 mp3/m4a/wav 导入报“提取封面失败” | `downloaders/local_downloader.py:185` | S |
| B 站已有字幕仍下载并转码整段音频（修复后新笔记会显示 B 站内嵌播放器） | `downloaders/bilibili_downloader.py:50` | S |
| B 站多集课程链接不带 `?p=` 时逐集请求 | `downloaders/bilibili_downloader.py:189` | S |
| 正文每次保存都会重建阅读页并跳回顶部，打断播放和回答 | `MarkdownViewer.tsx:433,995,1036` | M |
| 晚到的列表响应覆盖刚改的名称 | `store/taskStore` 的 `syncNotes` | S |
| 完成提示中的“打开阅读”可能打开上一篇 | `DistillQueueToast`、`DistillQueuePanel`，改用 `openNoteSource` | S |
| 批量导入新建的文件夹不出现在侧栏 | `folderStore.loadFolders` | S |
| 关闭再打开播放器会丢失进度，倍速与静音显示不符 | `MiniMediaPlayer.tsx:633` | S |
| 桌面壳崩溃后后端残留并占用端口，下次无法启动 | `src-tauri/src/lib.rs`，建议 Windows Job Object | M |
| 截图时间落在片尾时整篇失败 | `utils/dynamic_frames.py:217` | S |
| 必剪转写请求无超时且持有全局锁 | `transcriber/bcut.py` | S |
| 重启中断批量任务后，合集总览不再生成 | `jobs/recovery.py:86` | S |
| 未处理异常缺少 CORS 头，界面误报网络问题 | `exceptions/exception_handlers.py:31` | S |
| Docker 镜像缺少 `requirements-agent.txt`，知识助手不可用；刷新设置页白屏；nginx 60 秒超时 | 各 Dockerfile、`nginx/` | S |

## 四、性能

| 问题 | 位置 | 量 |
| --- | --- | --- |
| `GET /notes` 返回全部正文与字幕：300 篇约 62.5 MB，超过前端 10 秒超时，且每个任务完成后重取 | 需要可选的摘要模式，存储、`taskStore`、阅读页一起改；摘要不得进入 `/notes/import` | L |
| GZip 9 级压缩在事件循环上执行，大响应期间所有请求停顿 | `backend/main.py` | S |
| 状态灯每 5 秒启动一次 ffmpeg 与 ffprobe；`app.log` 不轮转 | `routers/config.py:430`、`utils/logger.py`、`BackendHealthIndicator.tsx` | S |
| 复习、相关笔记、概念反链、检索每次重新解析全库 | 建议按 `(mtime_ns, size, inode)` 缓存小摘要，仅缓存 3 秒前写入的文件 | M–L |
| 内容切分是平方级：1 小时视频 7.8 秒，带 30 张图 28 秒 | `gpt/request_chunker.py:99` | S |
| 每条诊断事件扫描全部笔记的记录 | `services/note_diagnostics.py:124` | S |
| 任务列表持锁读取最多 50 篇笔记，SSE 首包在事件循环上执行 | `jobs/manager.py:1050`、`jobs/events.py:63` | S–M |
| 整理计划的生成、确认、撤销重复读取全库 | `services/organizer.py:27,953` | M |
| 助手读取单篇笔记时加载全库 | `services/library_search.py` 的 `_find_note` | S |
| 40 篇以上单独排队会占满线程，接口停止响应 | `routers/note.py` 的 BackgroundTasks | M |
| 流式回答时旧回答与整页反复重绘 | `ChatPanel.tsx:329`、知识助手页 | S–M |
| 截图重复抽取已有的帧 | `services/note.py` | S |

## 五、需要维护者决定

- 安装包内的 chromadb 缺少 `onnxruntime`，无法建索引：移除（约小 19 MB）或补齐（约大 9 MB）。
- 安装包中其他用不到的依赖（与上一项合计估计 25–28 MB），需在 Windows 上构建验证。
- `tools/deploy_studio_release.py` 等 4 个脚本依赖仓库中不存在的 `deploy_local_release.py`。
- `backend/build.bat`、`build.sh` 会覆盖并删除 `backend/.env`。
- 前端约 1.2 MB 未引用图片、约 2.1 MB 未引用源文件；`backend/app/enmus` 兼容层。
- `AGENTS.md`、`docs/AGENT_HANDOFF.md`、`docs/AGENT_STATE.json` 仍描述 0.6.2 / 0.7.0，其中本机路径与安装版本只有维护者能确认。
