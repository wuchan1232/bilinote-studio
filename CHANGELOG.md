# Changelog

## [1.1.0] — 2026-12-27

重做**教程笔记、字幕翻译和思维导图**，并整理阅读界面与设置，详见 [1.1.0 发布说明](docs/releases/1.1.0.md)。

### Added

- **教程步骤版**：每一步带操作、参数、注意、应看到的结果、补救办法、截图和原片时间；可勾选进度、切换详细与精简、编辑时换图；导出的 Markdown、Obsidian 和网页都带步骤。
- **漏步与数值检查**：软件类教程在本地对照字幕，提示可能漏掉的片段，确认费用后可补上；对不上字幕的数值标为待核对。
- **换成步骤版**：旧的教程笔记可逐篇转换，先确认模型与费用，原版本和已有截图保留。
- **批量操作**：笔记可批量归档、恢复和彻底删除，右键打开操作菜单。
- **护眼模式**：在 设置 → 外观 中开启。
- **骨架屏**：笔记列表、正文、错题库、知识助手和设置页载入时显示，换成正式内容时不跳动。

### Changed

- **字幕翻译**：改为后台任务，显示进度，可停止和续译，已译的句子不重复请求；没有翻译时写明原因；可设置自动翻译范围和译文语言。
- **思维导图**：节点改为短句，可点回正文；去掉运行时的外部网络请求，导出的网页断网可用。
- **长教程合并**：分段结果按顺序拼接，不再让模型改写步骤；截图在步骤的时间范围内选取。
- **阅读工具栏与目录**：重新排列工具栏，目录合并为正文左上角一个入口；切换笔记时列表立即响应，已打开的问答或原文面板保持打开。
- **设置**：从 9 页减为 8 页，“运行状态”与“关于”合并，“音频听学”移到“语音”。
- **候选视频**：知识助手一轮最多展示 8 条，默认露出 3 条，勾选后才显示生成选项。
- **一键升级结构化笔记**：先确认模型与费用，并保留原有截图。
- **外观**：统一切换、开关和按钮样式，提高不显眼文字和控件的对比度。

### Fixed

- **编辑**：改完一段后点“完成”，不再因工具栏移位而没有反应；目录标重在编辑正文后不再消失。
- **阅读区**：展开的关联选项不再被题目盖住；从题目或图片打开问答时，工作区不再横向偏移；切换笔记时工具栏不再左右跳动；浅色主题下代码块恢复清晰。
- **笔记列表**：高亮区域内都能打开笔记；同一时间只展开一个下拉。
- **知识助手**：执行或撤销整理计划后，卡片留在原位；切回窗口时不再闪出“正在读取会话”。
- **选字**：题目和按钮文字不再可选中，正文与原文仍可复制。
- **代理**：本机地址和 `NO_PROXY` 中的模型服务改为直接连接。
- **动画关闭时**：载入很快的页面不再闪出骨架屏。

## [1.0.2] — 2026-12-26

可靠性与性能维护版本，重点是**不丢笔记内容、不重复付费、大笔记库更流畅**，详见 [1.0.2 发布说明](docs/releases/1.0.2.md)。

### Changed

- **许可证**：自本版本起采用 PolyForm Noncommercial 1.0.0。
- **备份内容**：补上此前遗漏的上传原始文件（可选）、封面和助手会话；默认备份不再包含平台登录 Cookie 和带密码的代理地址，在新电脑上恢复后需重新登录平台账号。
- **B 站视频**：已有字幕时不再下载音频，新笔记改用 B 站内嵌播放器。
- **请求次数**：Responses 协议不再叠加 SDK 的隐藏重试；结构化升级超时后默认不再重发付费请求；Anthropic 未设上限时按 8192 输出 token 请求，减少长笔记拆分。
- **性能**：
  - 任务列表、知识助手、整理计划、复习与检索减少重复读取笔记库。
  - 流式回答时不再重绘旧回答；长字幕切分不再逐行重建请求。
  - 状态灯不再反复启动 FFmpeg；`app.log` 限制为 4 份、每份 5 MB。
- **安装包依赖**：移除 31 个不再使用的后端依赖。

### Fixed

- **笔记编辑**：改名、翻译字幕或其他笔记完成后，正在编辑的内容不再丢失；保存后停在原处，不打断播放与回答。
- **笔记保存**：笔记目录改名失败或学习记录暂时无法读取时，不再丢失已生成的笔记、批注和闪卡；个别损坏的笔记不再影响整个笔记库。
- **备份恢复**：先完整校验再写入，按笔记合并，不再出现重复目录；取消 512 MB 上限；永久删除后又恢复的笔记可以重新生成；换数据目录后，上传的视频仍可播放。
- **重复付费**：总结完成后，截图、命名、翻译、保存失败或应用重启，重试直接使用已有结果；排队中的笔记不能重复提交；字幕翻译一批失败时保留其他批次；取消升级后不再保存结果。
- **长笔记与字幕**：修复结构修复时截断长笔记、YouTube 字幕时间戳全部为零、纯音频文件无法生成笔记，以及视频末尾截图失败。
- **问答与知识助手**：兼容更多上游流式格式，已完整显示的回答不再因连接异常变为失败；模型长时间思考时不再误报超时。
- **批量与合集**：重启后继续的批量任务会生成合集总览；导入新建的文件夹立即显示；不带 `?p=` 的 B 站多集链接不再逐集请求。
- **播放器**：关闭后重新打开，保留进度、倍速与静音。
- **桌面端**：后端无法启动时弹窗提示；应用异常退出后后端随之结束，不再占用端口。
- **必剪转写**：请求增加超时，断网不再卡住后续转写。
- **浏览器扩展（1.2.2）**：发布包补上遗漏的 `content.js`，恢复提交页面字幕；桌面端关闭时减少后台启动次数。
- **Docker**：镜像包含知识助手依赖，刷新设置页不再白屏，长请求不再 60 秒中断，构建不再带入本地配置与凭据。

### Security

- 默认备份中不再残留已清除的 API 密钥；模型列表的错误信息与日志不再回显密钥。
- 移除桌面壳中未使用的命令执行接口。

## [1.0.1] — 2026-12-22

稳定性与数据安全维护版本，重点围绕**「Obsidian 同步防误覆写与并发保护、离线独立图文导出、笔记生成 503 自动退避重试、任务队列保存异常自愈与确认弹窗修复、本地原片重关联与转写校验加固」**完成可靠性收口，详见 [1.0.1 发布说明](docs/releases/1.0.1.md)。

### Added

- **Obsidian 同步防误覆写与并发保护**：引入同步指纹基线、改名追踪、外部改动/无基线/多匹配冲突拦截与确认前二次校验；冲突决策支持「取消 / 另存副本（分配独立 `bilinote_source_id`）/ 确认覆盖」；附件采用先写后引、防覆盖与防删策略，并升级写锁为进程内线程锁加操作系统内核排他锁。
- **离线独立图文导出能力升级**：增强 Markdown ZIP、Obsidian ZIP、Obsidian 直写与单文件 HTML 内嵌图片均完整保留截图与图注，支持重复图片去重、缺图详情列表与正文占位、畸形图片编码单图降级、流式大小上限保护（单图 `8 MiB`、总计 `32 MiB`）与 Windows 保留文件名（含上标变体）过滤。
- **笔记生成 HTTP 503 自动退避重试**：新增面向 `HTTP 503` 的可控退避重试策略（默认最多 `3` 次含首次，支持 `Retry-After`、随时取消与按模型保存默认次数），严格隔离历史任务与非笔记生成调用。
- **本地原片失效重关联**：本地原片缓存失效或移动后，阅读页右下角提供「重新关联原片」入口（`PUT /api/notes/{task_id}/media-link`），重新关联后恢复画中画播放与 `HTTP 206` 分段拖动，内置严格路径与目录白名单校验。

### Changed

- **笔记生成默认超时与高级选项同步**：笔记单次模型请求默认超时调整为 `240s`（兼容环境变量覆写，不影响非笔记请求），完善缺失用量的「未知」展示；多 P 合集批量入队同步传递智能关键帧、B 站评论勘误与生成选项，分块器支持单次图片数量上限约束。
- **结构化知识笔记排版与阅读体验优化**：优化知识笔记单段直出排版规则与截图尺寸预判，提升阅读位置恢复稳定性，并保留 B 站分 P 时间戳链接参数（`?p=N`）。

### Fixed

- **任务队列保存异常自愈与中断提示**：笔记落盘失败时保留可恢复草稿并支持队列一键「恢复保存」（零重复模型调用）；摘要阶段中断任务重启时准确提示外部请求状态未知与潜在费用，二次重启不覆盖既有状态。
- **任务队列浮窗确认弹窗交互修复**：修复固定展开与悬停展开模式下打开确认弹窗时的悬停自动关闭冲突、单次 `Escape` 或遮罩点击误关父浮窗及弹窗关闭后的焦点恢复问题；新增按钮连点去重与失败错误提示，并补充端到端无头浏览器回归测试。
- **本地转写前置校验与静态检查修复**：修复本地 Whisper 模型缺失检查为 fail-closed 拦截，避免无模型时误入生成流程；清理导出工具模块的正则表达式 ESLint 错误并加固 Linux 环境下无头测试浏览器启动参数。

## [1.0.0] — 2026-12-16

首个正式稳定里程碑版本，围绕**「DeepSeek 官方能力全栈适配、Chrome / Edge 浏览器扩展免配直连、工作台与设置中心体验收口、中文/空格路径兼容加固与正式版完整交付」**完成核心闭环打磨，详见 [1.0.0 发布说明](docs/releases/1.0.0.md)。

### Added

- **DeepSeek 官方多模态与联网生态整合**：
  - 官方 DeepSeek 渠道支持 `/v1/tools/search` 联网检索、Anthropic 兼容协议原生联网检索、`/v1/tools/asr` 在线语音转写与 `/v1/tools/tts` 官方语音听学（支持 `Stella` / `Tide` 音色）；
  - 官方预设云端服务商的名称、API 地址与调用协议锁定为只读保护，防止误改破坏官方扩展能力识别，同时保留自定义第三方服务商的完整编辑自由度；
  - 外部联网检索默认启用（配置官方 DeepSeek 密钥后开箱可用 DeepSeek Search），移除冗余开关；当模型原生联网不可用或上游拒绝时自动转入外部检索并持久化该模型的回退状态，支持随时手动切回原生搜索。
- **Chrome / Edge 浏览器扩展免配直连（Native Messaging）**：
  - 安装包与桌面设置页支持一键注册 Chrome / Edge 本机原生消息通道（`com.bilinote.studio`），扩展固定官方 ID 后开箱即连，无需手填端口或令牌；同时保留可折叠的手动配对码与密码掩码查看入口；
  - 扩展弹窗重新设计为精简状态卡片，缓存已验证连接并仅在需要时重连，支持 B 站 / YouTube 收录查重、携带页面字幕一键提交及任务幂等去重。
- **音频听学来源清晰化与动态配置**：
  - 设置页「音频听学」按当前生效语音引擎（系统语音 / DeepSeek 官方 / OpenAI 兼容）动态显隐对应参数，并提供常用模型与音色预设建议；
  - 阅读页听学浮窗新增音轨来源徽标（如 `DeepSeek · Stella` / `系统语音`），区分本地与云端合成来源。
- **桌面正式版「关于」页升级**：
  - 重构为「版本与更新 / 项目与隐私 / 文档与社区」三组结构化信息卡，明确标示正式版形态、本机隐私与 DPAPI 密钥策略，并提供仓库、使用指南、更新日志与问题反馈直达入口。

### Changed

- **聚焦桌面学习体验，移除实验性移动伴侣模块**：移除尚处于实验阶段的局域网/Tailscale 移动伴侣 PWA 页面、独立后端服务与配置项，集中打磨桌面端核心工作台与浏览器扩展闭环。
- **新建笔记与设置中心全面重构**：
  - 新建笔记页收拢为一体化输入卡片，优化各选项切换时的零位移稳定性，修复加载与封面图占位异常及制卡标签边距问题；
  - 设置中心新增「连接与集成」独立分区与全设置关键词直达搜索，重新梳理「常规」「模型与 API」布局，收敛冗余控件；上下文窗口选项精简为 `128K` / `256K` 两档；
  - 统一侧栏与选项卡的纯色选中高亮与文字层次，去除生硬描边与冗余分割线；
  - 扩展能力下暂时隐藏尚待完善的语义检索设置入口（保留底层接口以便后续迭代）。
- **连接与集成界面精细化**：优化浏览器扩展配对操作层级与长扩展 ID 防截断布局；MCP 客户端配置改为不可误改的等宽代码预览面板与结构化工具清单。

### Fixed

- **DeepSeek 官方语音流式 WAV 与原生联网限次兼容**：
  - 修复 DeepSeek 官方 `/v1/tools/tts` 返回流式 WAV 头部（`0xFFFFFFFF` 长度哨兵）导致合成失败的问题，校验有效 PCM 帧对齐并写出标准有限长度 WAV 文件头；
  - 修复阅读问答同时启用本地工具与 DeepSeek 原生联网检索时因单轮搜索次数上限触发异常的问题，放宽 DeepSeek 混合工具轮次上限并在已有有效检索结果时将超限视为软停止。
- **Windows 含空格与中文安装路径兼容加固**：强化冻结后端与本机原生消息通道的短路径/引号与 UTF-8 编码处理，降低安装在含空格或中文目录下启动与扩展通信异常风险；统一修复若干前端表单状态、焦点管理、IME 组合输入与异步竞态问题。
- **音频听学朗读稿标点规整**：消除结构化要点与避坑说明拼接时偶发的连续双句号问题。
- **知识助手整理计划可靠性增强**：增加整理计划工具调用校验与异常自动纠偏，避免模型仅口头声称已提交计划而未生成可确认计划卡的问题。

## [0.10.0] — 2026-12-14

围绕**「正文块级原位编辑、浏览器一键捕获、FSRS v5 科学间隔重复与图像遮挡制卡、本地 MCP 互联、移动伴侣 PWA、多模态关键帧与评论勘误、跨笔记概念反链及语音听学」**完成的综合功能与体验升级版本，详见 [0.10.0 发布说明](docs/releases/0.10.0.md)。

### Added

- **结构化笔记块级原位编辑与持久撤销/重做**：阅读页右上角新增悬浮铅笔编辑入口，展开为毛玻璃胶囊工具条（撤销 / 重做 / 退出）并联动 `Ctrl/Cmd+Z`、`Ctrl/Cmd+Y` / `Ctrl/Cmd+Shift+Z` 与 `Esc`；点击单段进入极简无按钮原位编辑框，失焦自动保存、清空内容自动删块（可通过撤销恢复），并保留 AI 原版快照支持一键恢复，同时兼容普通 Markdown 分块编辑与乐观锁冲突保护。
- **Chrome / Edge MV3 浏览器扩展与安全配对**：新增轻量浏览器扩展与桌面端配对开关（独立可吊销配对令牌 + 精确扩展来源放行），支持在视频播放页查看本地收录状态并附带页面字幕一键送入蒸馏队列。
- **FSRS v5 科学间隔重复与图像遮挡闪卡**：复习本升级至 FSRS v5 调度算法，支持 4 档评分（重来 / 困难 / 良好 / 容易）实时预览下次复习间隔；新增基于笔记截图的图像遮挡框选制卡与刷题遮罩交互，并优化弹窗在窄屏与桌面端下的自适应滚动布局。
- **本地标准输入输出 MCP Server**：内置 `BiliNoteBackend --mcp` 本地只读服务与设置页配置生成（覆盖列表、检索、读取、概念查询与默认关闭的按需入队开关），支持在支持 MCP 的桌面 AI 客户端中直接检索和引用本地视频笔记库。
- **局域网 / Tailscale 移动伴侣 PWA**：新增默认关闭、按需启用的独立端口轻量移动端页面（`mobile.html`），采用独立访问令牌、白名单字段投影与敏感路由隔离，支持在手机端浏览笔记、FSRS 刷卡与离线缓存听学。
- **关键帧信息密度筛选与 B 站评论/弹幕勘误**：智能关键帧提取引入信息密度评估以优先保留高信息量画面；支持抓取并清洗高赞评论/弹幕中的勘误线索注入笔记生成提示词。
- **跨笔记概念反链与合集跨集对照跳转**：基于 SQLite 倒排索引自动维护跨笔记核心概念反向链接，编辑正文后实时更新；合集课程总览笔记支持携带 `?t=` 时间戳的跨集章节锚点跳转。
- **要点与复习语音听学**：支持极速朗读（本地系统语音）与播客改写双模式按需合成音频（支持 HTTP Range 拖动播放），桌面阅读页与移动伴侣端均可使用。

### Changed

- **新建笔记页精简与交互统一**：默认笔记类型调整为「知识笔记」置前、「教程笔记」置后；统一视频来源切换、下载质量与取帧方式选项视觉与禁用引导；精简高级选项抽屉中的低频模型分段与计费估算项。
- **编辑态命中范围与零位移排版打磨**：编辑模式独立收敛命中区域至标题与正文内容本身，避免误触左侧引用区与右侧时间戳；悬停边框改为零占位叠层绘制，进入编辑态保持 `0 px` 折行与纵向位移。
- **安装包随附移动伴侣静态资源与打包隐藏导入补全**：Windows x64 安装包同步内置 `mobile_dist` 静态页及卸载清理钩子，并补齐新增后端模块的打包隐藏导入清单。

### Fixed

- **撤销栈与后端规范化同步**：修复结构化编辑保存后因字段规范化导致重做栈被误清或需多次点击撤销的问题，改用规范化键序比对并保持初始版本锚定。
- **闪卡刷题弹窗窄屏裁切**：修复小视口下闪卡弹窗底部评分按钮被截断的问题，改为弹性滚动容器与自适应图片限高。

## [0.7.0] — 2026-12-13

围绕**「长任务断后可续与限流平滑、复习合集与混合检索升级、Obsidian/Anki 外带及桌面端一键运维与发布流水线」**完成的功能迭代与安全性加固版本，详见 [0.7.0 发布说明](docs/releases/0.7.0.md)。

### Added

- **任务队列重启恢复**：应用重启后保留并标记中断任务为可继续状态，支持单条与一键全部继续。
- **Groq 免费版限流排队**：转写与总结阶段遇到速率窗口时自动排队等待，减少 429 触发导致的任务失败。
- **本地 Whisper 转写选项增强**：默认开启 VAD 语音活动检测，支持固定识别语言与基于视频标题的提示词引导（显式配置 `WHISPER_INITIAL_PROMPT` 优先）。
- **细粒度任务进度汇报**：任务队列支持展示下载百分比、转写进度与分段进度（第 x/N 段）。
- **笔记自动命名与手动改名**：支持笔记自动命名以及通过重命名弹窗手动调整标题。
- **今日复习入口与每日提醒**：左侧导航栏新增今日复习入口与每日待复习提醒。
- **Obsidian 与 Anki 同步导出**：支持直接写入指定 Obsidian 库目录，并支持通过本地 AnkiConnect 推送闪卡。
- **混合检索（关键词 + 可选语义检索）**：支持在设置中按需启用语义检索并与关键词检索结果融合排序。
- **合集课程总览笔记**：支持针对合集课程生成统一课程总览笔记。
- **运行状态页一键安装 FFmpeg**：桌面端运行状态页支持一键下载、校验并安装 FFmpeg。
- **应用内签名自动更新底座**：集成 `tauri-plugin-updater` 更新检查与安装能力及签名打包支持（本版标准安装包暂未启用签名，启用签名发布时提供 `.sig` 与 `latest.json`）。

### Changed

- **代码健康与质量门禁**：后端统一枚举引用至 `app.enums`，前端 ESLint 错误清零并接入 CI；后端测试改按单文件独立进程执行并接入 `pnpm typecheck:studio` 门禁；新增 Windows x64 安装包自动构建与草稿发布工作流（`.github/workflows/release.yml`）。

### Fixed

- **并发、限流与进度稳健性**：修复任务重启恢复中的并发竞态重置风险；拦截限流配置非有限值并为时长未知/0 秒音频提供保守最小时长计费；修正进度汇报仅在任务状态写入成功后提交去重状态。
- **前端异步竞态与导出反馈**：修复重命名弹窗后台刷新覆盖未保存输入、复习提醒计数过期响应覆盖以及语义检索设置开关切换竞态；修正 Anki 同步部分或全部失败时的报错提示并保留导出弹窗。
- **安全与安装/更新防护**：限制 AnkiConnect 仅允许本机回环地址；对语义检索与合集概览错误文本中的敏感凭据样式字段进行脱敏；强化 FFmpeg 一键安装的 HTTPS 源与重定向校验、下载大小上限、Zip-Slip 路径防护及临时目录配对原子替换回滚；加强自动更新公钥/全 HTTPS 端点校验与检查序号防覆盖，并补齐后端新增模块的打包隐藏导入。

## [0.6.2] — 2026-12-08

围绕**「恢复后能继续用、搜到后能准确打开、大库流畅稳态交互」**完成的体验、性能与可靠性修订版：打通 Windows DPAPI 跨机密钥恢复前后端闭环并杜绝静默清空原密文，升级桌面全库搜索相关性三档排序与双入口统一来源直达，完成两阶段前端工程化性能优化（依赖瘦身、首屏懒加载、书架与字幕虚拟列表、分片持久化、增量单飞同步与就绪轮询）及 5 项界面交互稳定性精修。详见 [0.6.2 发布说明](docs/releases/0.6.2.md) 与 [0.6.2 验收记录](docs/releases/0.6.2-validation.md)。

### Fixed

- **服务商 DPAPI 密钥跨机恢复闭环与防静默清空**：
  - 前端完整映射 `api_key_decryption_failed` 与 `api_key_configured` 状态（`providerRecovery.ts`），服务商列表卡片展示语义徽标「需重填密钥」，存在解密失败的未启用官方预设不再折叠遮蔽，编辑页展示单句 `role="alert"` 引导告警；
  - 消除 `providerStore.updateProvider` 合并列表空/掩码 `apiKey` 导致覆盖库中 DPAPI 密文的隐患：启用开关仅发 `{ id, enabled }`，编辑保存仅在用户输入非空且非掩码新密钥时发送 `api_key`；提交新密钥后经服务端安全回读确认，失败或回读不明绝不提前清标；
  - 仅在 `apiKeyDecryptionFailed === true` 时禁用「获取列表 / 测试连通 / 能力检测」，不影响原本无需 API Key 的本地模型（如 Ollama）。
- **桌面 `/library/search` 相关性倒挂修复**：`backend/app/services/library_search.py` 的 `search_notes` 升级为三档排序（规范化完整标题精确命中 → 标题命中全部检索词 → 仅正文命中，同档按 `note_id` 稳定升序再分页）；标题与正文双命中时按标题定档并保留正文摘录、版本、章节与 UTF-16 偏移（`match_kind: "body"`），不改动知识助手检索与响应结构。
- **侧栏检索与命令面板导航分裂及键盘/IME 缺陷修复**：
  - 新增共享工具 `librarySearchNavigation.ts`，统一映射搜索命中至 `NavigationSource` 并统一经 `openNoteSource` 打开（自动加载详情、同步归档/文件夹状态并校验版本有效性，失效时短提示且不误跳）；
  - 命令面板改词立即清空旧 `contentHits` 并引入轮次号隔离过期异步响应，接纳远端标题与归档命中并按 `note_id` 去重（同笔记优先保留正文定位），去除正文摘录中重复的章节标题前缀；
  - 侧栏检索与命令面板均支持 `↑/↓/Enter/Escape`、函数式状态步进（防同帧快按丢步）、可见滚动（`nearest`）与中文 IME 组合输入保护，侧栏完整保留分页与滚动恢复。

### Changed

- **类型门禁扩容与两阶段前端工程化优化**：将 `modelForm/**/*.ts(x)`、`LibrarySearch.tsx`、`NoteHistory.tsx` 及新增工具模块纳入 `tsconfig.studio.json`；移除 9 个零引用依赖与 4 个冗余图标文件，将 `NoteForm` 及低频弹窗转为 `React.lazy`，首屏直载 JS 压降至 **`792.5 KB / 1350 KB`**；书架与双语字幕接入 `@tanstack/react-virtual` 虚拟列表并将播放时钟改为瞬态订阅；`OrganizerPage` 与 `ModelSelector` 拆分记忆化与细粒度状态订阅；IndexedDB `taskStorage` 改为按任务分片持久化（兼容旧整数组自动迁移清理）；`syncNotes` 改为增量导入、单飞去重并保护同步中新增在途任务；`useTaskPolling` 等后端就绪后再启动；笔记与对话图片默认 `loading="lazy" decoding="async"`。
- **界面交互稳定性精修**：弹窗关闭改为纯 `opacity` 渐出与保活挂载防缩放变形；复习库弹窗锁定最低高度并抽离共用生产控制器 `reviewBankState.ts`（防跨状态借卡、防答题后旧缓存复活及晚到修改覆盖）；`MarkdownHeader` 切笔记顶栏防先完整再收缩闪烁；`NoteForm` 链接框逐字输入不打乱、无 blur 按 Enter 统一规范化分享文案/裸 BV 号并防护中文 IME 组合提交，「解析合集」与清除按钮改为并排 flex 布局零遮挡。
- **全仓版本号同步与公开包发布**：通过 `tools/sync_version.py` 将 10 处应用版本位点对齐至 `0.6.2`，完成公开 Windows x64 安装包构建与 `38484` 洁净运行时审计。

## [0.6.1] — 2026-12-06

围绕**桌面端本机通信鉴权与 CORS 收紧、SQLite 并发写锁与整库恢复安全、Windows DPAPI 跨机恢复降级、前端核心 TypeScript 静态类型门禁与全仓版本号自动化校验**完成的安全与工程底座加固修订版，详见 [0.6.1 发布说明](docs/releases/0.6.1.md) 与 [0.6.1 验收记录](docs/releases/0.6.1-validation.md)。

### Security

- **桌面受控模式会话令牌鉴权（`X-Studio-Token`）与桌面 CORS 收紧**：Tauri 启动 Sidecar 时由 OS 原生 CSPRNG（Windows `BCryptGenRandom` / Unix `/dev/urandom`）生成 32 字节随机十六进制会话令牌，仅定向注入后端子进程 `STUDIO_IPC_TOKEN`（不写入父进程环境）；后端新增纯 ASGI 中间件 `StudioAuthMiddleware`（常量时间校验，仅对浏览器原生只读标签/SSE 开放同源 `?studio_token=` 兜底，写操作与整库备份严格要求请求头），桌面受控模式收紧 CORS 为 `tauri://localhost` 与 `https?://tauri.localhost`，开发/Docker 模式保持向后兼容；前端全链路（Axios、`chatStream`、`organizer`、`jobs` SSE、媒体流、封面/图片代理与整库备份 Blob 下载）完成无感适配。
- **`.env.example` 默认改为回环绑定**：将 `BACKEND_HOST` 默认值从 `0.0.0.0` 收紧为 `127.0.0.1`（容器编排文件独立显式覆盖），并更新 Windows DPAPI 与 Studio 端口说明。

### Fixed

- **SQLite 并发锁与整库恢复安全加固**：为 SQLAlchemy SQLite 连接统一启用 `PRAGMA journal_mode=WAL`、`synchronous=NORMAL`、`busy_timeout=10000`；整库 `.zip` 恢复前拦截运行中/排队中的后台任务，覆写 `bili_note.db` 前先 `engine.dispose()` 释放旧连接句柄。
- **Windows DPAPI 跨机/重装解密失败优雅降级**：新增 `try_decrypt_secret()`，恢复含密文备份并在其他设备读取供应商列表时不再抛出 HTTP 500，降级为空密钥并输出 `api_key_decryption_failed: true` 引导重填。
- **Docker 镜像源错配与环境变量透传修正**：`Dockerfile.complete` 改为读取 `/etc/os-release` 动态适配 `$VERSION_CODENAME`，移除手工环境变量截断列表，并标注容器部署为社区/实验性维护。
- **悬浮播放器拖拽态 `iframe` 指针穿透兜底与版本号兜底漂移修复**：为 `MiniMediaPlayer` 交互态 `iframe` 补充 `pointer-events: none`；修正 `system_maintenance.py` 检查更新兜底版本残留 `"0.5.0"` 的漂移问题。

### Changed

- **前端核心目录 TypeScript 静态类型门禁与三路 CI 闭环**：新增 `BillNote_frontend/tsconfig.studio.json`（覆盖 143 个核心源文件，清理 8 个文件存量类型错误），新增 `pnpm run typecheck:studio` 与 `scripts/check-studio-types.mjs` 自动接入 `pnpm test:release`；新增零依赖版本号校验同步脚本 `tools/sync_version.py`（覆盖 10 处应用版本位点）并接入 `.github/workflows/checks.yml`；CI 新增 `rust-tauri` 门禁执行 `cargo check --locked` 与 `cargo test --lib --locked`。

## [0.6.0] — 2026-12-04

围绕**知识助手全面重构（SSE 真实流式、统一 LangGraph 工具循环、1A 新安全模型、B 站/YouTube 跨平台视频发现与一键批量蒸馏、可点击来源卡、标签对照计划卡与存为新笔记）、播放器/原文参照/图片查看器/设置页深度体验打磨、以及首屏轻量化与工程底座加固**完成的综合功能与体验升级版，详见 [0.6.0 发布说明](docs/releases/0.6.0.md) 与 [0.6.0 验收记录](docs/releases/0.6.0-validation.md)。

### Added

- **知识助手流式与行动闭环**：全仓由「资料库助手」更名为「知识助手」（主路由 `/assistant`，保留 `/organizer` 自动重定向与 `/api/organizer/*` 兼容）；新增 `POST /api/organizer/sessions/{id}/messages/stream` 真实 SSE 流式端点、`POST /api/organizer/sessions/{id}/enqueue-candidates` 服务端 `candidate_id` 防注入批量入队端点及 `POST /api/organizer/sessions/{id}/save-note` 一键存为标准 `records-v2` 新笔记端点。
- **跨平台视频发现与候选蒸馏卡**：新增 `backend/app/services/video_search.py` 支持 B 站/YouTube 检索、已入库去重与 B 站 `-412` 风控 3A 外部搜索降级引导；新增 `VideoCandidatesCard` 严格以 `defaults.generation` 为默认生成模型（2A）、展示费用提示并联动 `distillQueueStore` 实时进度条与一键打开成稿。
- **结构化检索加权与可视化计划对照**：`library_search.py` 引入分层字段加权（标题 > 标签 > 章节/核心结论 > 正文）、中文短语二元组召回与 `list_library_overview` 总览；新增 `PlanActionCard`（笔记标题可点击直达 + `set_tags` 逐篇原/新标签增删对照）与库内来源卡直达原笔记章节。
- **原文参照即时搜索与图片查看器 25% 缩小**：原文参照面板新增关键词即时过滤、`<mark>` 高亮与上/下一处匹配跳转；图片灯箱查看器最小缩放下限放宽至 `25%`。

### Changed

- **统一工具循环与前端流式重构**：后端以单一 LangGraph `_agent_node` 替代旧版正则双轨分流并移除前端静态范围选择器与 `1200ms` 轮询；新增独立懒加载 `AssistantMarkdown` 渲染器；前端按需拆包 `LegacyMarkdownBody`、`MiniMediaPlayer` 与合集面板，首屏直载 JS 从 `1349.9 KB` 压降至 `889.4 KB / 1350 KB`。
- **悬浮播放器、阅读悬窗与设置页精修**：播放器将字幕开关与模式合并为单胶囊热切换（4 档轮切、零重载），优化贴底透明字幕与关闭钮等距，升级 8 向连续等比缩放与原地落位并常驻速开圆钮样式；阅读页顶部续读条 `4.5s` 自动上收贴顶小半圆（点击再展开、仅操作或点 `×` 关闭），底部「已到文末」`4.5s` 自动淡出并改用强调色半透明柔光胶囊；重构设置页浅/深色卡片层次与对比度，修复存储明细行悬停底纹、模型折叠图标及新建/生成弹窗边框细节。

### Fixed

- **跨平台 CI 与向量残骸清理**：修复 `pnpm test:release` 在 Linux CI 与 Node 22+ 下的浏览器探测与 TS 加载问题；清理 `related_notes.py` 失效的可选向量分支，消除无用 `vector_db/` 残留。

## [0.5.0] — 2026-12-02

围绕**前端阅读渲染性能、三栏开关零漂移流畅度、毛玻璃合成层瘦身、悬浮播放器贴底锚定与微交互/无障碍减动效打磨**完成的性能与体验升级版，详见 [0.5.0 发布说明](docs/releases/0.5.0.md) 与 [0.5.0 验收记录](docs/releases/0.5.0-validation.md)。

### Performance

- **播放时钟与批注弹窗状态隔离**：新增独立 `playbackClockStore` 并将 `SelectionAnnotationDialog` 拆为懒加载组件，音视频播放与批注弹窗连续输入期间主阅读正文树重渲染均降至 `0` 次。
- **结构化阅读器细粒度记忆化**：拆出记忆化的 `NoteSection`、`HoverBubble`、`AnnotationPopover` 与 `MorphingQuizCapsule`，悬停切换句末批注点正文重渲染降至 `0` 次，打开详注/展开自测题仅局部更新对应节点。
- **三栏开合过渡冻结正文宽度**：新增 `freezeReaderWidth` 接入左侧栏、目录与 AI 助手/原文参照分栏切换，同时懒加载 `RelatedNotesSection`，12 倍长笔记过渡中间帧 Layout 耗时降至 `0.40–2.50 ms`，阅读锚点漂移 `0 px`。
- **按需启用毛玻璃合成层**：`.reading-block-pick` 仅在可见态启用 `backdrop-filter`，阅读页常驻毛玻璃层数从 43 降至 9。

### Changed

- **迷你播放器缩放贴底锚定**：`MiniMediaPlayer` 贴底状态在容器/窗口缩放后保持 `16px` 底距，手动上移至中部时保持原位置。
- **悬停防抖与全站无障碍减动效补全**：句末批注悬停气泡与段落勾选按钮新增 `135ms` 显示防抖（移开立即隐藏，键盘焦点与已选中态即时响应）；收敛 `.quiz-opt` 过渡属性；为其余 12 个 CSS/CSS Module 文件补齐应用级与系统级 `reduced-motion` 守卫。

## [0.4.2] — 2026-11-27

围绕**长文/多段知识笔记二次合并（Pass 2）与教程合并结构化 JSON 渲染稳定性**完成的紧急质量修复版，详见 [0.4.2 发布说明](docs/releases/0.4.2.md)。

### Fixed

- **结构化合并与修复 Prompt 补全 Schema v1 模板**：抽取统一 `STRUCTURED_NOTE_SCHEMA_TEMPLATE`，同步接入 `STRUCTURED_NOTE_INSTRUCTIONS`、`KNOWLEDGE_CONSOLIDATE_PASS2_INSTRUCTIONS`、`TUTORIAL_STRUCTURED_MERGE_INSTRUCTIONS` 与 `_repair_json_once`，并补齐 Pass 2 / 教程合并开启 `screenshot` 时的截图标注约束，消除长文合并阶段模型自行编造 `chapters` / `concept_block` / `comparison_table` 等非标准字段导致结构化渲染退化的问题。
- **非标准变体 JSON 幂等无损适配**：`structured_note` 新增 `_coerce_variant_document` / `_coerce_variant_section` 幂等适配器，可将模型偶发输出的 `chapters`、`summary`、`concept_block`、`comparison_table`/`param_table`/`troubleshooting_table`、字典/单串箭头 `flow_chain`、嵌套局部批注及顶层单/多道 `quiz` 无损转换为标准 Schema v1 文档；`_normalize_quiz` 升级为三阶段答案匹配（完整正文全等 → 独立/带分隔符标号 → 唯一无歧义子串），避免首字符碰撞与反义子串误判。
- **损坏裸 JSON 落盘拦截红线**：`UniversalGPT._parse_or_fallback_structured` 新增 `_looks_like_unparsed_structured_json` 守卫，拦截无法解析的损坏/截断结构化 JSON（含未闭合 ```` ```json ```` 代码块与带前导语截断 JSON）直接落盘当普通正文渲染，同时继续放行合法纯文本 Markdown。

## [0.4.1] — 2026-11-25

围绕**带图长文（X Article / 静态配图）多模态视觉理解分块稳定性、阅读/失败状态机一致性、付费重生成与蒸馏队列确认守卫及阅读顶栏防裁切**完成的专项质量修复版，详见 [0.4.1 发布说明](docs/releases/0.4.1.md) 与 [隔离环境真实验收报告](docs/0.4.0-fix-validation-2026-11-25/VALIDATION_REPORT.md)。

### Fixed

- **静态配图视觉理解分块错配修复**：修正带图 X Article 等无视频时间轴（全 `0.0s` 转录段）静态配图进入多模态视觉理解时误报 `ValueError: 视频图片与时间范围数量不一致，拒绝错配` 的问题；`_prepare_local_image_evidence` 对非空静态配图将 `video_image_ranges` 置 `None` 改走预算顺序分块（且落盘规范化为 `evidence.video_image_ranges == []`），同时完整保留有时轴视频 `VideoReader` 动态抽帧的时间范围对齐链路与 `pass2` 不重复发图约束。
- **阅读页与失败态状态机加固**：修复首次生成无正文失败态、有历史可读正文的重生成失败态、跨任务切换及空版本回退场景下的视图残留、Hooks 稳定性与版本选择问题；首次无正文失败态禁用无关阅读工具栏与 `Ctrl+.` 快捷键，历史可读版重生成中/失败期间始终保留旧版正文与滚动位置。
- **顶栏单行防裁切与单入口恢复**：修复 `1000px~1280px` 侧栏展开时阅读顶栏按钮换行、重叠与裁切问题（全 756 组布局矩阵零违规）；收敛恢复入口为顶栏单入口并打通 `save_recovery` 零模型请求重试保存恢复。

### Changed

- **付费重生成与蒸馏队列确认守卫**：新增 `RegenerateConfirmDialog`，在首次失败重生成、诊断弹窗重生成与蒸馏队列重试/取消路径均执行明确的费用/取消确认，取消确认保证 0 请求，未知提交沿用同请求 ID 续交。

## [0.4.0] — 2026-11-23

围绕**全源知识输入（X / 小宇宙 / 网页 / 本地 PDF·MD·TXT）、默认简体中文与外语双语字幕翻译、深度阅读批注与 SRS 复习闭环、桌面原生效率与数据主权**完成的全四阶段里程碑升级，详见 [0.4.0 发布说明](docs/releases/0.4.0.md) 与 [0.4.0 验收记录](docs/releases/0.4.0-validation.md)。

### Added

- **多源内容输入与 X 多视频无缝拼接**：新增 X/Twitter 图文+视频双通道及短多视频/引用视频 FFmpeg 无缝拼接（含进度条可点击截断小白点）、小宇宙播客单集、通用技术文章网页（`bs4`/`lxml`）与本地 PDF/MD/TXT 文档直出（零 AGPL 依赖，使用纯 Python BSD-3-Clause `pypdf`）。
- **外语双语字幕翻译与专用翻译模型**：中文笔记生成时自动静默顺带翻译外语字幕并永久落盘缓存；支持在「设置 → 模型与 API」单独配置字幕翻译模型（默认跟随主模型）；支持增量补译缺失段落、二分拆批防截断以及原文参照面板与播放器一键重译。
- **正文批注、SRS 复习调度与专题自测**：新增正文划词个人批注与助手解答一键沉淀批注；复习库升级为间隔重复（SRS）到期调度；新增跨笔记专题综合自测（`TopicQuizDialog`）与语义相关笔记推荐（`RelatedNotesSection`）。
- **桌面原生效率与数据主权**：新增全局快捷键捕获、系统托盘一键蒸馏、`Ctrl+K` 命令面板与 GitHub Releases 检查更新；新增「设置 → 存储与维护」页，提供浅/深色自适应分类占比分布条、临时音视频缓存（含 `.clips.json`）一键清理及整库 `.zip` 备份恢复。

### Changed

- **悬浮播放器深度体验打磨**：本地视频默认展开且首帧零飞移；关闭后左下角保留高透毛玻璃速开圆钮；展开/收起底座与靠边侧 0px 静止纯对角缩放；右上角关闭钮与四角缩放热区完全解耦；鼠标移出播放器 `2 秒`后悬浮播放栏与关闭钮自动淡出（并清除残留焦点，不收起视频画面）；收起态悬浮字幕支持双语自然折行。
- **默认简体中文输出与 URL 解耦**：全链路默认输出简体中文并支持一键切换“跟随原语言”；输入页自动识别平台来源。

## [0.3.0] — 2026-11-21

围绕**极速启动、无感后台蒸馏队列、单实体悬浮音视频回看、沉浸复习闭环与课程级批量生产**完成的全四阶段升级，详见证据报告 [0.3.0 隔离环境真实流程验收报告](docs/0.3.0-real-flow-validation-2026-11-20/VALIDATION_REPORT.md)。

### Added

- **单实体卷帘悬浮音视频播放器（`MiniMediaPlayer`）**：彻底统一音频/视频回看为单一实体——默认收起为 `248×36px` 影院黑玻璃迷你音频条与无缝一体凹弧顶耳，贴顶自动下翻字幕；抓顶耳上拉实时卷展 16:9 视频（拉满无缝转全向自由拖框），触底继续下拉实时压扁回音频条；近边高阻尼防越界墙与无过冲丝滑落点手感，支持四角 16:9 等比缩放、时间点点击直达、原文参照三向联动与 B 站/YouTube 嵌入回看。
- **后台蒸馏队列 SSE 与无感导轨通知**：新增 `backend/app/jobs/` 任务总线与 `/api/jobs/events` 实时 SSE 推送；左侧导轨新增随动镂空遮罩动态「新建笔记」图标与强调色数字球（仅新建笔记页悬停展开预览，阅读页悬停静默），并支持三档完成提醒（全部完成/逐条完成/静默）。
- **课程级多 P 合集导入与 `.srt/.vtt` 字幕直出**：新增 `/api/ingestion/*` 合集解析与勾选批量入队（自动建同名文件夹、防重复标注、费用确认弹窗）；支持拖入本地 `.srt/.vtt` 字幕文件（UTF-8/BOM/GBK）跳过下载与语音转写直接生成结构化笔记。
- **旧版笔记批量结构化升级与 4 格式外带**：新增 `/api/notes/batch-upgrade-structured` 与原生 `<dialog>` 费用确认批量升级；导出新增 Obsidian 增强 Markdown（含 YAML Frontmatter 与 Callout）及 Anki `.tsv` 闪卡。
- **沉浸复习闭环与结构化思维导图**：复习本支持错题/避坑整卡原位重练、翻卡自检、掌握状态流转（`ever_wrong` / `mastered`）及跨路由 1.6s 脉冲锚点直达；结构化现代思维导图与精简版内置「生成设置」弹窗同步落地。

### Changed

- **极速冷启动与前端首屏瘦身**：后端 `create_app` 冷启动降至约 `1.0s`（9 项重型依赖延迟加载，0 预载）；前端路由与重组件按需拆包，首屏直载 JS 压在 `1307.4 KB / 1350 KB` 预算内；Tauri 端改为异步 FFmpeg 检测与多领域模块解耦（`domains/`、`llm/`、`enums/`），100% 兼容既有 `bili_note.db`、`records-v2` 与 DPAPI 密钥存储。

## [0.2.0] — 2026-11-18

自公开 `0.1.0-preview.31` 以来的首个正式里程碑版本，详见 [0.2.0 发布说明](docs/releases/0.2.0.md) 与 [0.2.0 验收记录](docs/releases/0.2.0-validation.md)。

### Added

- **结构化阅读器与高透毛玻璃详注**：支持结论高亮、下划线、动态强调色波浪线、防挤压对比表、因果链，以及句末 1:1 柔光锚点触发的悬停预览气泡与毛玻璃详注卡片。
- **原位膨胀章节自测与复习本**：支持三级判题视觉层次、解析展开、核对清单、「去问助手」一键打包追问，新增 `/api/notes/{task_id}/learning-state` 与 `/api/learning/review-bank` 持久化及跨笔记错题/高频避坑回顾。
- **已有笔记一键结构化升级**：新增 `/api/notes/{task_id}/upgrade-structured`，保留历史版本的同时升级为结构化阅读视图；支持本地视频 Range 媒体流回看。
- **分用途默认模型与 Windows DPAPI 密钥加密**：新增 `/api/ai_purposes` 统一管理笔记生成、阅读问答、资料库助手默认模型；新增 `secret_store.py` 在 Windows 下通过系统 DPAPI 加密保护 API 密钥。

### Changed

- **工作台交互与动效全面打磨**：动态开合笔记本图标、宽屏防晃动侧栏开关、以按钮为中心的纯百分比放射性深浅模式切换、阅读助手更利落的开关阻尼、主导航与筛选动效、段落选块零占位重做以及顶部百分比防挤压预留宽度。
- **新版带图文档**：新增 `doc/showcase/studio-0.2.0/` 5 张隔离预览实机配图，全面重写 `README.md`。

## [0.1.0-preview.31 预发行版] — 2026-10-31

相对公开 preview.8 的累计更新，详见[预发行说明](docs/releases/0.1.0-preview.31.md)和[本次验收](docs/releases/0.1.0-preview.31-validation.md)。

- 新增全文查找、阅读分栏与图片引用、聊天中断恢复、按需联网和来源读取。
- 增加取消生成、资料库范围澄清、本地视频封面与上传及图片代理保护。
- 右下角只保留后端管理入口，移除独立主题及后台运行浮层。
- 修正安装器按文件名强制结束同名程序的问题，安装和卸载改为要求先退出后重试。


> Studio 发行更新列在前面，上游历史保留在后面。当前公开预发行版为 `v0.1.0-preview.31`；`preview.9` 至 `preview.30` 为本地迭代。

本项目所有重要变更记录于此。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Studio 0.1.0-preview.8] - 2026-10-12

相对公开`preview.1`的累计更新。源码、应用版本和独立安装包已完成实际新安装/旧包升级验收，GitHub检查、公开发行和匿名下载核验均已完成。完整说明见[发布说明](docs/releases/0.1.0-preview.8.md)。

### Added

- 教程/知识两类笔记、动态取帧、来源时间证据和局部重蒸馏，新修订采纳为独立版本。
- 生成用量、请求尝试、参数快照、费用估算与固定来源的两方案对照。
- 模型能力检测、资料库正文关键词检索、章节/转录读取和可回到原文的来源问答。
- 分组/全部目录、快捷横条、章节标记；笔记操作浮层与生成设置小窗。

### Changed

- 多段选文按一次选段合为一份引用，仍限制每条消息最多8份引用或附件。
- 阅读与资料库问答/整理协议配置一致；阅读联网入口收纳到聊天设置，当前资料库界面不启用联网。
- 更新标题栏、应用图标、工作区和设置页布局；详情栏及工具栏使用过渡与位置补偿。
- 公共提示词前缀置于动态来源前，记录可获得的缓存用量，不承诺缓存命中或固定节省比例。

### Fixed

- 长视频输出截断、请求过大、失败后计时和来源名称/阶段丢失；受理响应丢失时保留同一请求身份。
- 切换笔记或版本时目录占位延迟导致正文横向弹动，以及旧版本ID导致的重复挂载。
- 长时间拖动滚动条、目录跳转后立即手动滚动时详情栏偶尔不收起。

### Validation

- 阅读切换逐帧、13项手势/动画回归、专项前后端检查、当前前端/Tauri构建及本地兼容部署均有证据。
- 本次18份前端专项、前端/Tauri/NSIS构建及27个后端模块检查通过；314项中313项通过、1项可选公开视频检查跳过。最终附件已验证新安装、真实公开preview.1升级、数据保留、退出与日常原版隔离。
- 历史真实模型验证限于指定样本/通道；新的干净Windows虚拟机、所有供应商和真实长教程质量验收未完成。全仓TypeScript/lint仍有既有问题。

## [Studio 0.1.0-preview.1] - 2026-10-08

首个独立Windows x64预发行版，提供学习型笔记库、阅读/引用聊天、计划式整理、分用途模型和主题设置。见[首发公告](docs/studio/RELEASE_ANNOUNCEMENT.md)、[验证记录](VALIDATION.md)及[公开Release](https://github.com/wuchan1232/bilinote-studio/releases/tag/v0.1.0-preview.1)。

## 上游 BiliNote 历史

## [2.4.4] - 2026-06-23

### Security

- **升级 Starlette 0.46.1 → 0.47.2 修复 CVE-2025-54121**（[GHSA-2c2j-9gv5-cj73](https://github.com/advisories/GHSA-2c2j-9gv5-cj73)，#411）：旧版在解析 multipart 表单中的大文件时，`SpooledTemporaryFile` 从内存溢写到磁盘的 rollover 在事件循环线程内**同步执行**，攻击者可借大文件上传阻塞事件循环造成拒绝服务（DoS）。新版把该写入移到线程池。FastAPI 同步升级 0.115.12 → 0.116.2（其 starlette 约束由 `<0.47.0` 放宽，以容纳修复版本），与现有 pydantic / anyio / python-multipart 均兼容。

## [2.4.3] - 2026-06-23

### Fixed

- **Whisper `large-v3-turbo` 模型无法下载**（#402）：内置映射指向的 `Systran/faster-whisper-large-v3-turbo` 仓库已从 HuggingFace 下架（返回 401/404），点击下载会静默失败、状态一直显示「未下载」。改用社区维护的 CT2 转换版 `deepdml/faster-whisper-large-v3-turbo-ct2`（直链可达、含 `model.bin`，与 faster-whisper 的 `large-v3-turbo` 等价）。
- **模型下载失败时前端无任何提示**（#402 衍生）：`/transcriber_models_status` 此前只回传 `downloading`/`downloaded`，后台下载失败状态被丢弃。现新增 `model_download_state` 统一维护下载状态与失败原因，状态接口新增 `failed` 字段并透传 `error`；前端模型列表展示「下载失败」徽标 + 错误详情，按钮变为「重试」，并对新出现的失败弹出提示。

## [2.4.2] - 2026-06-17

### Fixed

- **Docker 部署打开显示 nginx 欢迎页**：`nginx/default.conf` 被 docker-compose（多容器）与 `Dockerfile.complete`（单镜像）共用，但两种模式对 `location /` 的需求相反（多容器需反代独立的 frontend 容器，单镜像需直接服务本地静态文件），导致其中一种部署方式总会回退到 nginx 默认欢迎页。现拆分为两份配置：`nginx/default.conf`（compose，反代 frontend 容器）与新增的 `nginx/standalone.conf`（单镜像，静态前端 + 本地 backend 代理）；`Dockerfile.complete` 改用后者并删除 Debian 默认站点，两种部署方式均恢复正常。

## [2.4.1] - 2026-06-17

### Added

- **YouTube Shorts 链接支持**：后端 URL 校验与 video id 提取支持 `youtube.com/shorts/<id>` 形态，Shorts 链接可正常提交生成笔记（#381）。

### Fixed

- **B 站 412（wbi/playurl 风控）**：B 站 `x/player/wbi/playurl` 网关新增 `dm_img_list`/`dm_img_str`/`dm_cover_img_str`/`dm_img_inter` + `web_location` 风控校验，缺失即返回 HTTP 412。多数视频网页内嵌 playinfo、yt-dlp 不调此 API；而网页不内嵌 playinfo、必须走 API 的视频（如 BV1X9L16oEgB）会撞上风控，刷新 cookie 无效、yt-dlp（含最新版）上游尚未适配。现于 wbi 签名前注入哑值 dm_img 风控参数（形态对齐 yt-dlp 自身 arc/search 用法）恢复 200（#410）。
- **B 站分 P 视频字幕取错集**：分 P 视频提交 `?p=N` 时，字幕优先链路未透传 p 参数，始终取第 1 集 cid，导致笔记内容与实际下载的 p=N 音频不一致。现从 `data.pages[N-1]` 取对应分 P 的 cid（#409）。

## [2.4.0] - 2026-06-07

### Added

- **可配置 Whisper 模型**：转写设置支持自定义 Whisper 模型与名称映射，可指定自定义 HuggingFace repo 或本地路径（新增 `backend/app/transcriber/whisper_models.py` + 测试），转写设置页可选择 / 配置模型。
- **关注公众号获取交流群**：关于页群二维码改为公众号二维码，关注公众号后回复「交流群」即可获取最新群二维码，避免群码过期失效。

### Fixed

- **浏览器扩展**：修复标题显示异常，优化脑图（Markmap）导出。

### Docs

- **GPU/CUDA 部署**：README 补全 GPU/CUDA 部署说明。

## [2.3.4] - 2026-05-27

### Added

- **一对一搭建服务二维码**：新增「BiliNote AI 笔记系统一对一搭建服务」二维码（README + 关于页），扫码加微信、备注「搭建服务」即可咨询。

## [2.3.3] - 2026-05-22

### Fixed

- **预构建 Docker 镜像数据持久化**：文档的 `docker run` 只挂了 `data/`（媒体缓存），而 SQLite 数据库（LLM 供应商配置 + 笔记历史）和笔记文件不在该卷下，导致删除 / 升级容器时丢失配置与历史。现将数据库重定向到 `/app/backend/data/bili_note.db`、笔记到 `data/note_results`（随 data 卷持久化）；README 更新为挂载 `data` / `config` / `static` / `models` 四个数据卷，并提示**勿**挂整个 `/app/backend`（命名卷会固化镜像内代码，导致 `docker pull` 升级不生效）。`docker-compose` 路径本就正确（`./backend:/app` 整目录绑挂），未受影响。

## [2.3.2] - 2026-05-22

### Fixed

- **后端启动崩溃（Docker）**：`python:3.11-slim` 基础镜像升级到 Debian 13 / glibc 2.41 后，`ctranslate2` 4.5.0 预编译库带「可执行栈」标记被 glibc 拒绝加载（`cannot enable executable stack ... Invalid argument`）。由于 `from faster_whisper import WhisperModel` 在顶层 import，import 失败直接拖垮整个后端启动 → 容器反复重启。升级 `ctranslate2` 4.5.0→4.6.0（wheel 加入 `noexecstack` 链接标志，从二进制层根治）
- **whisper 模型误报「离线模式找不到模型」**：下载（modelscope 自定义目录）与加载（faster-whisper HF cache）布局不一致导致命不中缓存。统一为下载 / 加载 / 完整性检测 / 损坏自愈都走 HF cache 布局，并向后兼容老 modelscope 目录
- **桌面端构建产物版本恒为 2.0.0**：Release 工作流在 `pnpm tauri build` 前从 git tag 注入版本号到 `tauri.conf.json`，使产物版本与 Release 版本对齐

## [2.3.1] - 2026-05-22

### Changed

- **更新微信交流群二维码**：旧二维码即将失效，替换 README 中 5 个交流群（群 1-5）的入群二维码。

## [2.3.0] - 2026-05-14

主线：一波部署与运行时韧性专项——Docker / 桌面端 / 在线引擎三端的"装不上、起不来、跑一半挂"问题集中清理，并新增全局代理与转写模型就绪门禁。

### Added

- **全局代理**：新增 `ProxyConfigManager`（`config/proxy.json` 持久化 + `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` 环境变量兜底）。一处配置同时作用于 LLM API、转写 API（Groq 等）、yt-dlp 视频下载、youtube-transcript-api 字幕拉取。前端「设置 → 下载配置」页新增代理卡片，会显示当前实际生效值（含 env 兜底来源提示）
- **转写模型就绪门禁**：`/generate_note` 在排队前检查本地转写引擎（fast-whisper / mlx-whisper）的模型是否已下载完整，未就绪直接拦截并返回 `reason=transcriber_model_not_ready`，不再让任务静默卡在首次大文件下载；前端引导用户去「音频转写配置」页下载
- **桌面端后端健康监控韧性**：Tauri 侧 spawn sidecar 后以 HTTP 探针轮询 `/api/sys_check` 判就绪并 emit `backend-ready`；`RunEvent::Exit` 钩子在 app 退出前 kill sidecar，杜绝孤儿进程占用 8483 端口；启动失败对话框展示原因 + 最近 stderr + 一键重启 / 复制日志
- `/sys_health` 重构为结构化健康响应 `{backend, ffmpeg, db, whisper_model}`；部署监控页显示 Whisper 模型本地下载状态
- 所有 Dockerfile 新增 `BASE_REGISTRY` build-arg，国内拉不到 docker.io 时可换 daocloud 等镜像源

### Fixed

- **whisper 模型损坏自愈**：`model.bin` 截断 / 损坏导致 `Unable to open file 'model.bin'` 死循环——加载失败时删除损坏目录、重新下载、重试一次；mlx-whisper 同样按 `config.json` 判定完整性
- **空 API Key 天书报错**：空 key 会让 httpx 拼出非法 header `Bearer ` 并抛 `LocalProtocolError: Illegal header value b'Bearer '`。新增 `build_openai_client` 在入口校验，给出「xxx 的 API Key 未配置」的清晰提示
- **新模型 temperature 不兼容**：OpenAI o1 / o3 / gpt-5 系列拒绝自定义 `temperature`，命中后就地去掉该参数重试，不消耗重试预算
- **桌面端「后端加载中」死循环**：`useCheckBackend` 重写——60s 总超时取代 `while(true)` 无限轮询，订阅 Tauri `backend-ready` / `backend-terminated` / `backend-startup-timeout` 事件；裸 `fetch` 探测避免启动期 toast 叠堆
- **CORS 漏配桌面端 origin**：补全 `tauri://localhost` / `https://tauri.localhost`，修桌面端 fetch 拿到 200 却被浏览器 CORS 拒绝读响应（表现为"连不上后端"但后端日志全 200）
- `/api/api/sys_health` 双 `/api` 前缀导致健康检查 404
- `docker-compose` 的 `restart: on-failure:3` 改为 `unless-stopped`，避免短暂崩溃后容器被永久打死；GPU compose 补齐 `healthcheck` / `restart` / `mem_limit`
- `Dockerfile.complete` 的 supervisord 用 `%(ENV_*)s` 透传环境变量给 backend 子进程（此前只白名单 2 个，`docker run -e` 配的变量后端看不到）
- `.env.example`：修正 `VITE_API_BASE_URL` 端口（8000→8483）、`WHISPER_MODEL_SIZE`（medium→tiny，首次启动不被 ~1.5GB 下载卡住）
- Onboarding：第 1 步后端连通检测改为自动重试 + Tauri 事件触发 + 手动重检按钮；第 2 步撞预置供应商名时改为更新已存在供应商而非报错
- 模型供应商列表卡片整行可点击切换（此前仅 icon 区域响应）
- `connect_test` 改用真实 chat completion 探测而非 `/v1/models`（后者在 key 无 inference 权限 / 供应商不实现该端点时会误判）

### Internal

- `backend/main.py` lifespan 拆为 `[startup 1/5]…[startup 5/5]` 分段日志，启动期异常可一眼定位死在哪一步
- `request.ts` 新增 `suppressToast` 配置位，预期内的失败（如 onboarding 撞名重试）不弹全局红 toast
- `CLAUDE.md` 勘误：移除不存在的 `app/messaging/` / `app/i18n/` / `worker_registry.py` 描述，修正 `events/` 路径，补 `pytest` / 前端 `typecheck` 命令

## [2.2.3] - 2026-05-09

### Fixed

- 前端 vite build 在 Docker / Tauri CI 中失败：`Rollup failed to resolve import '@tauri-apps/api/event'`。v2.2.0 加的 P1/P2 桌面端组件用了 `await import('@tauri-apps/api/event')` 与 `'@tauri-apps/api/core'`，但 `@tauri-apps/api` 只是 `@tauri-apps/plugin-shell` 的间接依赖，没在 `BillNote_frontend/package.json` 直接声明，Rollup 在 production build 时静态分析报"无法解析"
  - `BillNote_frontend/package.json`：把 `@tauri-apps/api` 加为直接依赖（`^2.10.1`，与 lockfile 中已有的 transitive 版本一致）
  - 本地 `DOCKER_BUILD=1 pnpm run build` 复现 + 验证修复

## [2.2.2] - 2026-05-09

补 v2.2.1 漏掉的 Tauri 桌面端 build 修复。

### Fixed

- 桌面端 Tauri 构建失败：v2.2.1 的 hotfix 只修了 Docker 镜像构建里的 pnpm 版本，`main.yml` 的 `pnpm/action-setup@v4 with: version: 'latest'` 没改，于是桌面端 build 仍然在 `Install frontend dependencies` 步报 `ERR_UNKNOWN_BUILTIN_MODULE: No such built-in module: node:sqlite`（pnpm 11 要求 Node 22+，但 main.yml 用的 node 20）。pin 到 `9.15.0`，与 Docker 侧一致。

## [2.2.1] - 2026-05-09

补 v2.2.0 ghcr.io 镜像构建失败。

### Fixed

- Docker 镜像构建失败：`v2.2.0` tag 触发的 ghcr.io 推送在 frontend-builder 第 5/7 步 `pnpm install --frozen-lockfile` 报 `ERR_UNKNOWN_BUILTIN_MODULE`。根因：`corepack prepare pnpm@latest` 拉到了 pnpm 11.0.9，而 pnpm 11 要求 Node 22+，跟我们的 `node:20-alpine` 不兼容。
  - `Dockerfile.complete` 与 `BillNote_frontend/Dockerfile` 的 pnpm 版本 pin 到 `9.15.0`（lockfile 由 pnpm 9 生成，匹配 Node 20）

## [2.2.0] - 2026-05-09

主线：浏览器插件功能与 web 端 NoteForm 完整对齐；桌面客户端 UX 与错误恢复一波重炼。

### Added — 浏览器插件

- 笔记选项与 web 端 NoteForm 完整对齐：
  - `style` 由自由文本改成 9 个预设下拉（minimal / detailed / academic / tutorial / xiaohongshu / life_journal / task_oriented / business / meeting_minutes），与 backend `prompt_builder.note_styles` 严格匹配（之前自由文本不命中 enum 等于没传——隐性 bug）
  - `format` 完整 4 个 checkbox（toc / link / screenshot / summary，原来只有 screenshot/link）
  - `extras` 文本框：拼接到 prompt 末尾的 ad-hoc 提示
- 多模态视频理解：`video_understanding` 开关 + `video_interval`（1-30 秒）+ `grid_size`（[r,c]，1-10），抽帧拼图喂视觉模型，提示需选视觉模型才生效

### Added — 桌面客户端

- **首启 4 步引导**（`/onboarding`）：后端连通性自检 → LLM 供应商 + 模型 → 转写引擎选择（默认推荐 Groq）→ Cookie 同步说明。完成后 `localStorage('bilinote-onboarded')` 标记，纯 web 端不打扰
- **Sidecar 健康度面板**：右下角浮动状态点（绿/黄/红，5s 轮询 `/sys_health`），点开抽屉看最近 200 行后端日志、一键重启后端（新增 Tauri command `restart_backend_sidecar`）、复制日志
- **启动期路径诊断**：Tauri `setup` 中检测安装路径含非 ASCII / 含空格 / 父目录不可写时，emit `backend-warning` 让前端顶端横幅显式告警，主动暴露 README 长期文字警告但无防御的"中文路径"等坑

### Changed

- Whisper 默认模型 size 从 `medium`（~1.5GB）改为 `tiny`（~75MB）：新装用户没主动设置时不再卡在首次大模型下载；高精度可在「音频转写配置」页主动切
- 切到 `fast-whisper` / `mlx-whisper` 且当前 size 未下载时，「音频转写配置」页保存前 confirm 体积提示，并推荐改用在线引擎
- Tauri sidecar 启动逻辑抽出 `spawn_backend_sidecar()`；child handle 存进 `SidecarHandle` state 以支持后续 restart
- sidecar stdout/stderr emit 时不再用 `format!("'{}'", ...)` 包引号，原文直传（前端 hook 兼容旧格式兜底剥引号）

### Fixed

- WhisperTranscriber 在半成品模型目录上死循环报 `Unable to open file 'model.bin'`：判定从「目录存在」改为「`model.bin` 落盘」，半成品目录会被识别并重新下载（PR `fix/backend-deploy-resilience`）
- `/api/deploy_status` 在没装 torch 的部署上 `ModuleNotFoundError: No module named 'torch'` 500：torch 改 try/except，未装时返回 `{available: false, torch_installed: false}`；transcriber 配置 + ffmpeg 也都裹 try，单项失败不再打死整个监控页（同上 PR）
- `routers/config._check_whisper_model_exists` 同步改用 `model.bin` 判定，避免「已下载」状态在监控页误报

## [2.1.4] - 2026-05-07

CI 工程化修复，无运行时行为变化。

### Internal

- 桌面端 Tauri 构建矩阵去掉 Linux（`ubuntu-22.04 / x86_64-unknown-linux-gnu`）。Linux 桌面端构建持续 17m+，且无对应分发渠道；Linux 用户继续可以走 Docker 镜像 (`ghcr.io/jefferyhcool/bilinote`)
- commitlint workflow 去掉无效的 `firstParent` input（wagoid/commitlint-github-action@v6 不支持，被忽略并打 warn）
- 规范 release merge commit 标题：`chore(release): vX.Y.Z`（合 master）/ `chore(release): merge release/X.Y.Z back into develop`（回灌 develop），让 commitlint 能正确识别。`RELEASING.md` §3 与 `CONTRIBUTING.md` §6.3 同步更新

## [2.1.3] - 2026-05-07

### Fixed

- DeepSeek 等非多模态供应商被 400 拒绝（issue #282）：`UniversalGPT.create_messages` 与 `_build_merge_messages` 此前**无条件**把 content 拼成 OpenAI 多模态数组 `[{"type":"text",...}]`，DeepSeek `deepseek-chat` 等模型不识别 `image_url` 变体直接报 `invalid_request_error`。`GPTFactory.from_config` 一律实例化 `UniversalGPT`，所以问题覆盖**所有**通过模型设置页接入的非多模态供应商，不止 DeepSeek。
  - 现按 `video_img_urls` 是否非空切换 content 形态：有图保留多模态数组（视觉模型不退化），无图退回 string。合并阶段历来不带图，统一改 string。
  - 与同包内 `deepseek_gpt.py` / `openai_gpt.py` / `qwen_gpt.py` 的 message builder 行为对齐。
  - 新增 `backend/tests/test_universal_gpt_content_format.py` 6 个 case 回归覆盖（含 `image_url` 字面 not-in JSON 断言）。

感谢 @voidborne-d 的修复（#345）。

## [2.1.2] - 2026-05-07

补 v2.1.1 上 ghcr.io 镜像构建失败的坑。

### Fixed

- Docker 镜像构建失败：v2.1.1 tag 触发的 ghcr.io 推送在 frontend-builder 第 7/7 步 `pnpm run build` 挂掉（vite `loadConfigFromBundledFile` 加载 `@tailwindcss/vite` plugin 时 1.5s 内异常退出）。
  - `Dockerfile.complete` 与 `BillNote_frontend/Dockerfile` 升 `node:18-alpine` → `node:20-alpine`：Tailwind v4 已不再支持 Node 18，Vite 6 也推荐 Node 20+
  - `Dockerfile.complete` 的 frontend 阶段同时复制 `pnpm-lock.yaml` 并改用 `--frozen-lockfile`，杜绝每次构建重解析 semver 拉到比本地新的 native dep
  - `BillNote_frontend/pnpm-lock.yaml` 强制入库（之前一直未提交，导致 CI / 本地依赖图持续漂移）
- README 联系社区段补上微信群二维码（之前只写"年会恢复更新以后放出最新社区地址"）

## [2.1.1] - 2026-05-07

工程化与文档收尾，无运行时行为变化。

### Added

- [`CONTRIBUTING.md`](./CONTRIBUTING.md) — 贡献指南，落地简化 Git Flow（master + develop + 短生命周期分支）+ 提交规范 + 合并规范
- [`RELEASING.md`](./RELEASING.md) — 发版手册（Release Manager 视角），含 release/* 流程 + 各商店人工上传步骤 + 自动发布所需 secrets
- `.github/ISSUE_TEMPLATE/{config,bug_report,feature_request}.yml` — 表单形式的 issue 模板，按工作区分类
- `.github/pull_request_template.md` — PR 模板，把 CONTRIBUTING §5.2 落成 checklist
- `.commitlintrc.json` + `.github/workflows/commitlint.yml` — commitlint CI（PR + push develop/master 时校验，自定义 type 白名单，兼容中文 subject）
- `.github/workflows/release-extension.yml` — `v*` tag push 时自动构建插件 .zip / .xpi / .crx 并挂到对应 GitHub Release（商店自动发布以注释形式预留）

### Changed

- 关于页二维码改为 `import @/assets/wechat.png`，不再依赖腾讯云 COS CDN，更新只需替换文件 + 跑构建
- 群聊 QR 替换为最新版本（`doc/wechat.png` + `BillNote_frontend/src/assets/wechat.png`）

### Removed

- 关于页 QQ 群联系方式（号 785367111，已不再活跃维护）
- 旧版 `.md` 格式 issue 模板（被新 yml 表单模板取代）

## [2.1.0] - 2026-05-07

本次发布的主线是**浏览器插件**和 **B 站字幕优先链路**。配合一些后端 / 前端体验修复。

### Added — 浏览器插件 (`BillNote_extension/`)

全新 Chrome / Edge / Firefox MV3 扩展。Vue 3 + Vite + UnoCSS，骨架基于 vitesse-webext。

- **入口四件套**
  - 工具栏 popup：识别当前 tab → 一键提交，紧凑展示标题 + 封面 + 进度
  - 视频页悬浮按钮：仅在支持平台注入，点击即触发任务
  - 右键菜单"用 BiliNote 总结此视频"：限定 4 个支持域名
  - 侧边栏（side panel）：详情视图 + 三模式切换
- **侧边栏三视图**
  - Markdown：渲染笔记，复制 / 下载 .md
  - 思维导图：基于 markmap-lib + markmap-view 的可缩放 mind map
  - AI 问答：复用后端 RAG `/chat/index`、`/chat/status`、`/chat/ask` 三件套，自动索引 + 多轮历史
- **设置页五大块**（搬入 web 端全部配置能力，今后插件即配置中心）
  - 通用：后端地址、连通性测试、默认供应商 / 模型 / 画质 / 截图 / 跳转 / 风格
  - 模型供应商：完整 CRUD、启用切换、连接测试、模型增删
  - 音频转写配置：fast-whisper / mlx-whisper / Groq / 必剪 / 快手 切换、Whisper 模型大小、本地下载状态、触发下载
  - 下载配置：每平台 cookie 显示、浏览器一键同步、手动粘贴
  - 部署监控：后端 / FFmpeg / CUDA / Whisper 状态总览
- **浏览器 cookie 直通**：`chrome.cookies.getAll` 一键把 `.bilibili.com` 等域 cookie 同步到后端 `/api/update_downloader_cookie`
- **B 站字幕浏览器抓取**：插件直接调 player API 拿字幕，借 host_permissions 自动带本地登录态 cookie，绕过 CORS；随提交以 `prefetched_transcript` 字段附给后端，后端跳过 `download_subtitles` + 音频转写，直接进 GPT 总结

### Added — 后端

- `BilibiliSubtitleFetcher`（`app/downloaders/bilibili_subtitle.py`）：直接调 B 站 player API 拿字幕，作为非插件场景下 yt-dlp 路径的更可靠替代
- `VideoRequest.prefetched_transcript` 字段：客户端预取的字幕直接落到 `<task_id>_transcript.json`，NoteGenerator cache-hit 自动复用

### Added — 前端 Web

- Zustand persist 迁移到 IndexedDB（#318）

### Changed

- 后端 CORS：从静态 origin 列表改为 regex，兼容 `chrome-extension://`、`moz-extension://`、`localhost`、`tauri.localhost`
- mlx-whisper 仓库 ID 改用 `MLX_MODEL_MAP`：`whisper-{size}-mlx` 命名（`large-v3-turbo` 例外），不再 hardcode 出 404
- BilibiliDownloader 从 `CookieConfigManager` 读取 cookie 并注入 yt-dlp cookiefile（#333）
- CLAUDE.md 补充 v2.0.0 引入的子系统说明（RAG / Chat、可选 Nacos+RabbitMQ、i18n、cookie/transcriber 管理器）以及浏览器插件 workspace

### Fixed

- AILogo：自定义供应商（`logo='custom'`）走兜底渲染时不再误报 `console.error`，未匹配的名称降级为 warn
- SettingPage `Model.tsx` 双栏布局加 `min-h-0 overflow-y-auto`：供应商列表过长时无法滚动
- 供应商开关切换不能实时生效（#336）
- `/get_all_providers` 中 301 行历史伪内置脏数据清理 + `add_provider` 加防御（强制 `type='custom'`、同名查重、错误向上抛）
- `/api/task_status` 拆 ResponseWrapper：插件侧进度条因未拆 `data` 全灰；同时把 `R.error` 翻译为 `status:'FAILED'`，避免 UI 卡在轮询循环
- ESLint / ESM `__dirname` 在 production build 中未定义（多个 docker / vite 配置修复）
- GitHub Actions 构建错误 + apt-get 安装失败 + 删除仓库内 ffmpeg 二进制
- 渲染时剥掉 backend 注入的 `> 来源链接：URL` 行（与 web 端 MarkdownViewer 一致），导出文件保留原行便于溯源
- 侧边栏布局收紧：完成后不再渲染 8 段进度条；标题压成单行；视图切换 + 复制 / 下载并入一行；历史任务从底部 details 改为顶栏下拉

### Internal

- 新增分支策略：`develop` / `release/x.y.z` / `master` git-flow
- 备份 backend SQLite DB 前 / 清理脏数据后均落盘存档
