<div align="center">

<img src="BillNote_frontend/src-tauri/icons/studio.png" width="84" height="84" alt="BiliNote Studio" />

<h1>BiliNote Studio</h1>

<p><em>把视频教程与课程合集，变成可精读、可回看、可自测、可追问的本地学习工作台</em></p>

<p>
  <a href="https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.0.1"><img src="https://img.shields.io/github/v/release/wuchan1232/bilinote-studio?label=release&color=2563eb" alt="Release" /></a>
  <a href="https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.0.1"><img src="https://img.shields.io/badge/platform-Windows%20x64-0ea5e9" alt="Platform" /></a>
  <a href="#从源码开发"><img src="https://img.shields.io/badge/frontend-Tauri%20%7C%20React-38bdf8" alt="Frontend" /></a>
  <a href="#从源码开发"><img src="https://img.shields.io/badge/backend-FastAPI-10b981" alt="Backend" /></a>
  <img src="https://img.shields.io/badge/LLM-OpenAI%20%7C%20Anthropic%20%7C%20Gemini%20%7C%20DeepSeek-ec4899" alt="LLM" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MITNC--1.0-dc2626" alt="License: MITNC-1.0" /></a>
  <a href="https://github.com/wuchan1232/bilinote-studio/stargazers"><img src="https://img.shields.io/github/stars/wuchan1232/bilinote-studio?style=social" alt="GitHub Stars" /></a>
</p>

<p>
  <strong>本地优先 · 自有密钥 · 一键安装</strong><br />
  免配 Python / Node 环境，下载桌面安装包即可开箱使用；数据与密钥完全留在你的本机。
</p>

<p>
  <a href="https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.0.1"><img src="https://img.shields.io/badge/立即下载-v1.0.1%20Windows-2563eb?style=for-the-badge" alt="立即下载 v1.0.1" /></a>
  &nbsp;
  <a href="docs/studio/USER_GUIDE.md"><img src="https://img.shields.io/badge/使用指南-User%20Guide-334155?style=for-the-badge" alt="使用指南" /></a>
</p>

<p>
  <a href="#60-秒完整演示">60 秒演示</a> ·
  <a href="#核心体验">核心体验</a> ·
  <a href="#功能速览">功能速览</a> ·
  <a href="#零配置体验-ui-预览">零配置体验 UI</a> ·
  <a href="CHANGELOG.md">更新日志</a>
</p>

</div>

---

BiliNote Studio 是基于 [JefferyHcool/BiliNote](https://github.com/JefferyHcool/BiliNote)（`v2.4.5`）独立维护的桌面版学习工作台。相比单纯的“视频转摘要”，它专注解决看技术课与长视频时的四个痛点：**字太多看不进去、回看原片来回切窗口、看完就忘、多 P 课程难整理**。

> **`v1.0.1` 稳定维护版**：强化 Obsidian 同步防误覆写与并发写锁、离线图文独立导出、笔记生成 `HTTP 503` 自动退避重试、任务队列保存异常自愈与确认弹窗修复、本地原片重关联及转写前置校验（详见 [v1.0.1 发布说明](docs/releases/1.0.1.md)）。

## 60 秒完整演示

https://github.com/user-attachments/assets/5f5a369b-4700-492c-8fc9-293330a5e9b1

> 演示包含完整学习流程（生成 → 结构化精读 → 悬浮回看 → 原位自测 → 知识助手 → 深浅切换）。需要本地保存可下载 [1080p@60fps 原画视频](doc/showcase/studio-0.6.2/BiliNote-Studio-0.6.2-Launch-Demo.mp4)。

---

## 核心体验

### 1. 高信噪比结构化精读 + 悬浮卷帘回看

主画布采用**渐进披露**排版：正文只保留核心结论、防挤压对比表与单行因果链；底层原理、原片案例与避坑提示收敛在句末柔光锚点中，悬停预览、点击展开毛玻璃详注，不挤压下方正文。

需要核对原片时，无需切回网页——底部悬浮迷你音频条向上一拉即卷展为 `16:9` 视频框，支持点击时间戳直达、双语实时字幕与原文三向联动，向下压回音频条且播放不断。

![结构化精读与渐进披露排版](doc/showcase/studio-1.0.0/01-reading-dark.png)

### 2. 原位自测胶囊与抗遗忘复习闭环

每个核心章节末尾内置折叠自测胶囊与核对清单，作答后原位展开判题层次与解析；做错的题不会石沉大海，可一键把题干、误选项与章节上下文打包发给阅读助手追问，并自动汇入跨笔记「错题与高频避坑」复习本，配合左侧「今日复习」提醒原位重练，也可直接同步到 Obsidian 或 Anki。

![原位自测胶囊与核对清单](doc/showcase/studio-1.0.0/02-quiz-light.png)

### 3. 并排阅读助手 + 跨库知识助手

- **阅读助手**：与正文并排分栏，支持划词多段引用、自测题一键带入追问、图文附件、联网核验、流式回复与长对话压缩。
- **知识助手**：支持全库笔记检索并直达原文；支持在软件内直接检索 B 站 / YouTube 候选视频并勾选批量生成；需要整理文件夹或标签时，严格遵循**「审阅计划 → 确认执行 → 支持撤销」**，不会擅自改写正文或永久删除笔记。

![并排阅读助手与上下文追问](doc/showcase/studio-1.0.0/03-assistant-split.png)

<details>
<summary>查看更多界面截图（一体化新建笔记 / 资料库整理计划 / 模型与 API 配置）</summary>

<br />

**一体化新建笔记：视频链接、本地素材、笔记类型与进阶选项收拢在统一输入卡片中**
![一体化新建笔记工作台](doc/showcase/studio-1.0.0/06-create-note.png)

**资料库整理计划：先逐项审阅变动，确认后再执行**
![资料库整理计划审阅](doc/showcase/studio-1.0.0/04-organizer-plan.png)

**分用途模型配置：生成、阅读问答与知识整理可分别指定模型并默认启用外部检索**
![模型与 API 配置页](doc/showcase/studio-1.0.0/05-settings-models.png)

</details>

---

## 功能速览

| 场景 | 你能得到什么 |
| :--- | :--- |
| **多源与批量生产** | 支持 B 站、YouTube、本地音视频、本地 `.srt / .vtt` 字幕直出及 PDF；支持多 P 合集批量入队、合集课程总览与旧笔记批量结构化升级 |
| **稳健后台队列** | 实时显示下载、转写与分段进度；软件重启后自动保留中断任务一键续跑；内置 Groq 免费版限流排队 |
| **精读与原位编辑** | 结论高亮、防挤压表格、毛玻璃详注、块级原位编辑与持久撤销、结构化现代思维导图、局部重蒸馏与两方案对照 |
| **回看与联动** | 单实体悬浮音视频播放器、时间戳精准跳转、实时双语字幕、跨笔记概念反链与 B 站 / YouTube 原片嵌入回看 |
| **自测、听学与外带** | 原位自测胶囊、FSRS v5 间隔重复与图像遮挡闪卡、今日复习提醒、要点与播客语音听学；支持 Markdown、Obsidian 同步与 Anki 推送 |
| **扩展与本地互联** | Chrome / Edge 浏览器扩展免配直连一键查重提交；内置本地只读 MCP Server，支持外部 AI 客户端检索本地笔记库 |
| **多模型与本地安全** | 原生支持 OpenAI / Anthropic / Gemini 协议与 DeepSeek 官方搜索/ASR/TTS 生态；数据本地留存，Windows 下密钥经系统 DPAPI 加密 |

---

## 快速开始

### 安装 Windows 桌面版（推荐）

1. 前往 [GitHub Releases (`v1.0.1`)](https://github.com/wuchan1232/bilinote-studio/releases/tag/v1.0.1) 下载 `BiliNote-Studio-1.0.1-windows-x64-setup.exe` 并安装。
2. 打开软件，在 **设置 → 模型与 API** 中填入你的大模型与转写服务配置。
3. 如需处理视频链接或本地音视频，可在 **设置 → 运行状态** 中按需一键安装 FFmpeg（仅阅读笔记或导入 `.srt/.vtt` 字幕与 PDF 无需 FFmpeg）。
4. 如需在 B 站 / YouTube 网页一键查重并提交笔记，可从同页下载浏览器扩展包，在 Chrome / Edge 加载即可自动免配直连。

<details>
<summary>安装包校验信息、数据目录与公开包说明</summary>

- **安装包**：`BiliNote-Studio-1.0.1-windows-x64-setup.exe`（`81,104,443` 字节）
- **安装包 SHA-256**：`82db51f4f0905413780ba7f97f721dbda63b6e83332f623547c48dfa6db03ac3`（Release 页附 `SHA256SUMS.txt`）
- **浏览器扩展包**：`BiliNote-Studio-Browser-Extension-1.0.1.zip`（`16,920` 字节，SHA-256 `f0fe2b7db468219bebd279bdf13eb5d338ed491ba08b804d0407c023822bfe9b`）
- **独立运行隔离**：应用标识 `com.bilinote.studio`，默认后端端口 `38484`（受会话随机令牌与 CORS 保护），用户数据目录 `%LOCALAPPDATA%\BiliNoteStudio`，与原版 BiliNote 完全隔离；Studio `0.2.0 → 1.0.1` 覆盖安装自动保留数据。
- **公开包裁剪范围**：为保持体积轻量与合规，不内置 FFmpeg（支持应用内一键安装）、本地 Whisper 权重、PyMuPDF 或抖音链接下载；其余阅读、编辑、自测、听学、整理、浏览器扩展、MCP 与导出功能完整保留。详情见 [用户指南](docs/studio/USER_GUIDE.md)。

</details>

### 零配置体验 UI 预览

只需安装 Node.js 与 pnpm，无需配置 API Key 或启动后端，即可在浏览器体验完整前端交互（使用内置示例数据，零模型费用）：

```powershell
cd BillNote_frontend
pnpm install
pnpm dev:warm
```

启动后访问 `http://127.0.0.1:21483/ui-preview.html`。

### 从源码开发

本地前后端开发隔离、测试命令与安装包构建请阅读 [DEVELOPMENT.md](DEVELOPMENT.md) 与 [RELEASING.md](RELEASING.md)。

---

## 隐私与已知边界

- **本地优先**：所有笔记、复习记录与设置默认保存在本机；仅在你主动生成、提问或联网检索时，将对应文本发送给你自行配置的服务商。
- **可逆管理**：归档与删除分离，知识助手仅支持审阅后整理，不具备永久删除正文或访问任意本地文件的权限。
- **平台边界**：当前公开安装包聚焦 Windows x64，尚未完成跨平台（macOS / Linux）实机发行验收。
- **单实例建议**：本地数据库按单桌面实例设计，请勿同时多开实例读写同一数据目录。

---

## 文档与版本记录

- [用户指南](docs/studio/USER_GUIDE.md) — 首次配置、功能详解与常见问题
- [更新日志](CHANGELOG.md) — 全版本变更明细
- [v1.0.1 发布说明](docs/releases/1.0.1.md) · [v1.0.0 发布说明](docs/releases/1.0.0.md) · [v0.10.0 发布说明](docs/releases/0.10.0.md)
- [UI/UX 设计规范](docs/ui-design-guide.md) · [贡献指南](CONTRIBUTING.md) · [第三方开源许可](THIRD_PARTY_NOTICES.md)

<details>
<summary>历史版本发布与验收归档（v0.3.0 – v0.7.0）</summary>

- `v0.7.0`：[发布说明](docs/releases/0.7.0.md) · [验收记录](docs/releases/0.7.0-validation.md)

- `v0.6.2`：[发布说明](docs/releases/0.6.2.md) · [验收记录](docs/releases/0.6.2-validation.md)
- `v0.6.1`：[发布说明](docs/releases/0.6.1.md) · [验收记录](docs/releases/0.6.1-validation.md)
- `v0.6.0`：[发布说明](docs/releases/0.6.0.md) · [验收记录](docs/releases/0.6.0-validation.md)
- `v0.5.0`：[发布说明](docs/releases/0.5.0.md) · [验收记录](docs/releases/0.5.0-validation.md)
- `v0.4.2`：[发布说明](docs/releases/0.4.2.md) · [验收记录](docs/releases/0.4.2-validation.md)
- `v0.4.0`：[发布说明](docs/releases/0.4.0.md) · [验收记录](docs/releases/0.4.0-validation.md)
- `v0.3.0`：[真实流程验收报告](docs/0.3.0-real-flow-validation-2026-11-20/VALIDATION_REPORT.md)

</details>

---

## 许可证与致谢

- **BiliNote Studio**（`Copyright (c) 2026 wuchan1232`）采用 **[MIT + NO CLAUDE License（MITNC-1.0）](LICENSE)**（`LicenseRef-MITNC-1.0`）：授予除 **Anthropic, PBC**（及其关联方、爬虫、训练/评估流水线与内部研究模型）外所有人的 MIT 风格自由使用、修改、分发与商用权限，并保留针对排除方的全部权利及文本数据挖掘（TDM）权利。
- 本项目基于 [JefferyHcool/BiliNote](https://github.com/JefferyHcool/BiliNote)（`v2.4.5`）演进而来，原始上游未修改代码保留其 **MIT License**（`Copyright (c) 2024 Jeffery Huang`），完整原文见 [UPSTREAM-BiliNote-MIT-LICENSE.txt](licenses/UPSTREAM-BiliNote-MIT-LICENSE.txt)。感谢上游作者及社区贡献者。
- 历史发行版本沿用各自发布时的许可条款（`v0.4.2` 及更早版本为 MIT；`v0.5.0` – `v1.0.0` 发布快照为 PolyForm Noncommercial 1.0.0）。
