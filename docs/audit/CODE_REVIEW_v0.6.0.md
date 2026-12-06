# BiliNote Studio 代码与工程架构审阅核实报告（v0.6.0）

- **审阅对象**：`wuchan1232/bilinote-studio`（本地主工作区 `e:\agy work\bilinote studio`）
- **核实基线**：`v0.6.0` 当前工作区源码（2026-12-06 逐项源码核验）
- **用途**：记录外部审阅报告对照真实源码核验后的有效问题、已实现/误判项及分批整改路线，作为跨会话整改的唯一基线。

---

## 一、分批整改路线（3 次会话闭环）

| 批次 | 状态 | 范围 | 备注 |
| :--- | :--- | :--- | :--- |
| **第 1 批** | **已完成（2026-12-06）** | 1. 归档本核实报告<br>2. SQLite `WAL` + `busy_timeout` + 整库恢复前活跃任务拦截与连接池释放<br>3. Windows DPAPI 跨机解密失败优雅降级<br>4. `.env.example`、`docker-compose*.yml`、`Dockerfile.complete`、`README.md`、`RELEASING.md` 与 `MiniMediaPlayer` 拖拽态 `iframe` 样式收边 | 已落盘并完成聚焦隔离单元测试验证 |
| **第 2 批** | **已完成（2026-12-06）** | `P0-SEC`：Tauri 桌面安装版 Sidecar 随机 `X-Studio-Token` 鉴权 + 收紧桌面安装版 CORS | Rust CSPRNG 生成令牌并定向注入 Sidecar、纯 ASGI 鉴权中间件、前端请求/SSE/媒体/备份下载全适配；后端单测 + `main.app` 隔离冒烟 + 前端脚本 + `vite build` + 离线 `cargo check --frozen` / `cargo test --lib --frozen`（2/2 通过）全绿，并已为 CI 补齐 `rust-tauri` 门禁 |
| **第 3 批** | **已完成（2026-12-06）** | `P1-QUAL` + `P2-REL`：新增 `BillNote_frontend/tsconfig.studio.json` 核心目录类型门禁并清理存量类型错误，接入 `pnpm test:release`；新增 `tools/sync_version.py` 统一校验/同步 10 处应用版本号并接入 CI | 清理核心目录 8 个文件类型错误（含 `request.ts`、`taskStore`、`sourceNavigationStore`、`HairlineCloseIcon`、`VideoBanner` 等）；同步修复 `system_maintenance.py` 残留的 `"0.5.0"` 兜底版本漂移；`typecheck:studio`、`check-studio-types`、`pnpm build`、`sync_version.py --check` 及单元测试全部通过 |

---

## 二、已核实的真实问题清单（共 7 项）

### 1. `[P0-SEC]` 桌面安装版 `38484` 端口缺乏会话鉴权且 CORS 过宽（第 2 批）
- **源码位置**：`backend/main.py`（`CORS_ORIGIN_REGEX` 与中间件配置）、`BillNote_frontend/src-tauri/src/lib.rs`（`spawn_backend_sidecar`）
- **问题事实**：当前 `CORS_ORIGIN_REGEX` 放行任意 `chrome-extension://`、`moz-extension://` 与任意端口 `localhost/127.0.0.1`，且 `/api/*` 无会话 Token 校验。
- **整改方向**：
  1. 桌面安装版由 Tauri 启动 Sidecar 时生成随机 32 字节 hex Token 通过环境变量传入，前端经 Tauri IPC 获取后在 API 请求中附带 `X-Studio-Token`；
  2. 桌面安装版仅允许 `tauri://localhost` 与 `https?://tauri.localhost` 源，移除无关扩展通配；
  3. 妥善处理 `/api/jobs/events`（SSE）、`/api/image_proxy`、`/api/media/*`、`/static/*` 等无法直接附带自定义 Header 的只读端点，并保持开发模式与 `ui-preview` 无感兼容。

### 2. `[P1-DATA]` 主 SQLite 数据库缺少 `WAL` / `busy_timeout`，恢复前未拦截活跃任务与释放连接池（第 1 批）
- **源码位置**：`backend/app/db/engine.py`、`backend/app/services/system_maintenance.py`
- **问题事实**：
  1. `backend/app/db/engine.py` 仅设置了 `check_same_thread=False`，未开启 `PRAGMA journal_mode=WAL` 与 `busy_timeout`（此前仅 `organizer_sessions.py` 独立库开启了 WAL）；
  2. `restore_library_backup_zip()` 恢复时未检查是否有运行中的蒸馏队列任务，覆盖 `bili_note.db` 前也未对 SQLAlchemy 连接池执行 `engine.dispose()`。
- **整改方向**：为 SQLite `engine` 注册 `connect` 事件配置 `WAL`、`synchronous=NORMAL`、`busy_timeout=10000`；恢复前若队列存在活跃任务则拒绝恢复并提示等待/取消，恢复写库前 `dispose()` 释放旧连接句柄。

### 3. `[P2-SEC]` Windows DPAPI 跨设备/重装系统恢复含密文备份触发 HTTP 500（第 1 批）
- **源码位置**：`backend/app/utils/secret_store.py`、`backend/app/services/provider.py`
- **问题事实**：`decrypt_secret()` 未捕获 `CryptUnprotectData` 失败异常（`OSError`）或损坏密文（`ValueError`），`ProviderService.provider_to_dict()` 直接调用之。若用户使用 `include_secrets=true` 备份并在另一台电脑/重装系统后恢复，读取 `/get_all_providers` 会直接抛 500。
- **整改方向**：新增安全解密辅助逻辑（保留底层异常能力同时在服务层安全降级），解密失败时回退为空字符串并在安全序列化结果中标记 `api_key_decryption_failed: true`，引导用户重填密钥而非崩溃。

### 4. `[P1-SEC / P1-OPS]` `.env.example` 与 `Dockerfile.complete` 滞后于 Studio 现状（第 1 批）
- **源码位置**：`.env.example`、`docker-compose.yml`、`docker-compose.gpu.yml`、`Dockerfile.complete`
- **问题事实**：
  1. `.env.example` 默认 `BACKEND_HOST=0.0.0.0` 且注释提示“不建议动”，并仍沿用早期 `8483` / `fast-whisper` / 明文存 `bili_note.db` 说明；
  2. `Dockerfile.complete` 基于滚动 `python:3.11-slim`（已切 Debian 13 `trixie`）却硬编码写入 `bookworm` APT 源，且 supervisord 仅静态透传 14 个早期环境变量。
- **整改方向**：`.env.example` 默认改为 `BACKEND_HOST=127.0.0.1` 并更新 Studio 端口与 DPAPI 说明；`docker-compose.yml` / `docker-compose.gpu.yml` 为容器显式兜底 `BACKEND_HOST=${DOCKER_BACKEND_HOST:-0.0.0.0}` 保持容器通信正常；`Dockerfile.complete` 动态识别 `/etc/os-release` 中的 `$VERSION_CODENAME` 替换源，头部注明 Docker 部署为社区/实验性维护，并避免丢弃新增环境变量。

### 5. `[P1-QUAL]` 前端缺乏核心目录 TypeScript 静态类型门禁（第 3 批 · 已完成）
- **源码位置**：`BillNote_frontend/tsconfig.studio.json`、`BillNote_frontend/package.json`、`BillNote_frontend/scripts/check-studio-types.mjs`
- **问题事实**：此前 `pnpm build` 与 `pnpm test:release` 均未运行 `tsc --noEmit`。
- **已完成整改**：新增 `BillNote_frontend/tsconfig.studio.json`（`ES2021` + 严格模式，覆盖 `types/`、`utils/`、`services/`、`store/`、`hooks/`、`DistillQueue/`、`StructuredNoteReader/`、`MiniMediaPlayer`、`VideoBanner`、`DesktopChrome`、`BackendInitDialog`、`CommandPalette`、`ReviewBankDialog`、`TopicQuizDialog`、`Storage`、`about`），清理上述核心范围内 8 个文件的存量类型错误，新增 `pnpm run typecheck:studio` 并通过 `scripts/check-studio-types.mjs` 自动纳入 `pnpm test:release` 与 CI。

### 6. `[P2-DOC / P2-REL]` 文档版本号断代与版本号多处手工维护（第 1 批修文档，第 3 批补同步脚本 · 已完成）
- **源码位置**：`README.md`、`RELEASING.md`、`tools/sync_version.py`、`.github/workflows/checks.yml`
- **问题事实**：`README.md` 曾残留 `0.3.0` 标题及过时描述；版本号散落在多处手工维护（实测发现 `backend/app/services/system_maintenance.py` 第 565 行兜底版本仍滞留在 `"0.5.0"`）。
- **已完成整改**：新增零依赖标准库脚本 `tools/sync_version.py`（支持 `--check` 只读校验与 `--write` 精确同步，以 `tools/build_editions.py` 的 `VERSION` 为真值源，覆盖全仓 10 处应用自身版本位点且绝不误改第三方依赖版本），已自动对齐 `system_maintenance.py` 漂移位点，补充隔离单测 `backend/tests/test_sync_version.py`，并将 `python tools/sync_version.py --check` 接入 `.github/workflows/checks.yml`。

### 7. `[P3-UX]` `MiniMediaPlayer` 拖拽/缩放期间 `iframe` 指针穿透兜底（第 1 批）
- **源码位置**：`BillNote_frontend/src/pages/HomePage/components/mini-media-player.css`
- **问题事实**：组件已使用 `setPointerCapture`，但在 `.is-dragging` / `.is-interacting` 态未给内部 `iframe.apple-pip-media` 附加 `pointer-events: none`，快速拖过跨域 `iframe` 边缘时存在偶发粘连风险。

---

## 三、核实为“已实现 / 报告误判”的条目（不重复改造）

1. **旧仓库名 `hc568871650` 硬编码引用（分册一 P2-REPO）**：全仓零残留；更新检查（`backend/app/services/system_maintenance.py`）与关于页（`about.tsx`）均已指向 `wuchan1232/bilinote-studio`。
2. **在线 `.zip` 备份损坏与 `Zip Slip` 防护（分册二 P1-DATA/SEC）**：`system_maintenance.py` 已使用 `src_conn.backup(dst_conn)` 做在线一致性快照，并完整校验盘符、绝对路径、`..`、Unix symlink 及 `dest.is_relative_to(tmp_root.resolve())`。
3. **网页抓取与图片代理 SSRF / 内存上限（分册二 P2-SEC）**：`media_io.py` 与 `web_page.py` 均已实现公网 IP 解析（`resolve_public`）、DNS Pinning 防重绑定、逐跳重定向校验与流式字节上限。
4. **SSE 断连资源回收（分册二 P2-PERF）**：`backend/app/jobs/events.py` 与 `backend/app/routers/chat.py` 均在 `finally` 中完成订阅注销或下游流取消关闭。
5. **LLM 生成与问答多协议“双轨割裂”（分册三 P2-ARCH）**：误判。`backend/app/gpt/gpt_factory.py` 已原生支持 `anthropic`、`gemini`、`openai-responses`、`openai-chat` 四种协议（`README.md` 过时描述已在本批同步修正）。
6. **`_repair_json_once` 未判 `finish_reason=length`（分册三 P2-LLM）**：`UniversalGPT._validated_response()` 已在解析前拦截 `finish_reason == 'length'` 并抛出 `IncompleteOutputError` 触发拆片重试。
7. **整理助手 Undo 竞态覆盖（分册三 P2-CONC）**：元数据操作基于本地 JSON 与状态机，`organizer.py` 已在四重锁内原子执行冲突校验与回滚，失败自动恢复。
8. **Zustand IndexedDB 高频写盘（分册四 P2-STATE）**：核心 Store 均带 `partialize`；`taskStore` 通过 `taskStorage.ts` 过滤高频进度字段并做浅比较；播放 `currentTime` 仅存组件局部 state。

---

## 四、中长期优化项（按需单独立项）

- **后端全局状态收敛至 `app.state`**（分册二 `[P1-ARCH]`）：改动面大，随模块重构逐步推进。
- **首屏 JS 进一步 `React.lazy` 瘦身**（分册四 `[P2-PERF]`）：注：`0.6.0` 首屏直载 JS 实际已压降至 `889.4 KB / 1350 KB`（非报告所述 `1307.4 KB`），后续按需针对低频弹窗做进一步懒加载。
- **SQLite `FTS5` 跨库检索与根目录文档整理**（分册一/三 `P3`）：按数据规模与发版节奏另行排期。
