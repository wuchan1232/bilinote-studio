export interface SettingSearchItem {
  id: string
  title: string
  section: string
  path: string
  targetId: string
  keywords: string
  desktopOnly?: boolean
  hideInQuick?: boolean
  localWhisperOnly?: boolean
}

const ALL_SETTING_ITEMS: SettingSearchItem[] = [
  // 常规
  {
    id: 'general-start-page',
    title: '启动页面',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-start-page',
    keywords: '启动 首页 默认页面 最近阅读 新建笔记 start home',
  },
  {
    id: 'general-restore-reading',
    title: '自动恢复阅读位置',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-restore-reading',
    keywords: '阅读 进度 位置 记忆 恢复 滚动 scroll reading',
  },
  {
    id: 'general-notification',
    title: '蒸馏完成提醒',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-notification',
    keywords: '通知 提醒 弹窗 完成 队列 蒸馏 notification alert',
  },
  {
    id: 'general-naming',
    title: '笔记命名方式',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-naming',
    keywords: '标题 命名 AI 命名 原标题 title naming',
  },
  {
    id: 'general-language',
    title: '笔记输出语言',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-language',
    keywords: '语言 中文 英文 跟随原文 输出 language zh',
  },
  {
    id: 'general-caption-auto',
    title: '自动翻译外语字幕',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-caption-auto',
    keywords: '字幕 翻译 双语 外语 自动 长字幕 费用 caption subtitle translate',
  },
  {
    id: 'general-caption-language',
    title: '字幕译文语言',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-caption-language',
    keywords: '字幕 翻译 译文 目标语言 双语 英语 日语 caption subtitle language',
  },
  {
    id: 'general-quick-capture',
    title: '全局快捷捕获',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-quick-capture',
    keywords: '快捷 捕获 剪贴板 热键 快捷键 Alt Shift B shortcut capture',
    desktopOnly: true,
  },
  {
    id: 'general-send-key',
    title: '发送快捷键',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-send-key',
    keywords: '回车 Enter Ctrl 发送 对话 快捷键 key',
  },
  {
    id: 'general-stream',
    title: '流式回复',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-stream',
    keywords: '流式 打字机 实时输出 对话 问答 stream',
  },
  {
    id: 'general-organizer-retention',
    title: '知识助手会话上限',
    section: '常规',
    path: '/settings/general',
    targetId: 'general-organizer-retention',
    keywords: '知识助手 会话 保留 历史 数量 清理 上限 organizer session',
    hideInQuick: true,
  },

  // 模型与 API
  {
    id: 'model-purpose-defaults',
    title: '默认用途模型',
    section: '模型与 API',
    path: '/settings/model',
    targetId: 'model-purpose-defaults',
    keywords: '默认 模型 笔记生成 阅读问答 知识助手 字幕翻译 用途 model default',
  },
  {
    id: 'model-web-search-mode',
    title: '联网方式',
    section: '模型与 API',
    path: '/settings/model',
    targetId: 'model-web-search-mode',
    keywords: '联网 搜索 原生搜索 外部检索 在线 查询 web search',
  },
  {
    id: 'model-context-window',
    title: '上下文容量',
    section: '模型与 API',
    path: '/settings/model',
    targetId: 'model-context-window',
    keywords: '上下文 窗口 容量 128K 256K 压缩 token context window',
  },
  {
    id: 'model-external-search',
    title: '外部检索服务配置',
    section: '模型与 API',
    path: '/settings/model',
    targetId: 'model-external-search',
    keywords: '外部检索 搜索 DeepSeek Search Tavily SearXNG API Key 联网',
  },
  {
    id: 'model-providers',
    title: '模型服务商与 API 密钥',
    section: '模型与 API',
    path: '/settings/model',
    targetId: 'model-providers',
    keywords: '服务商 提供商 API Key 密钥 地址 协议 DeepSeek OpenAI Anthropic Gemini Claude Ollama 中转 自定义 provider',
  },

  // 外观
  {
    id: 'appearance-theme',
    title: '浅色 / 深色 / 护眼模式',
    section: '外观',
    path: '/settings/appearance',
    targetId: 'appearance-theme',
    keywords: '外观 主题 深色 浅色 暗黑 夜间 护眼 暖色 跟随系统 theme dark light warm',
  },
  {
    id: 'appearance-accent',
    title: '主题强调色',
    section: '外观',
    path: '/settings/appearance',
    targetId: 'appearance-accent',
    keywords: '颜色 强调色 主题色 配色 高亮 批注 导图 accent color',
  },
  {
    id: 'appearance-font',
    title: '界面字体',
    section: '外观',
    path: '/settings/appearance',
    targetId: 'appearance-font',
    keywords: '字体 微软雅黑 Segoe 系统 font',
  },
  {
    id: 'appearance-font-size',
    title: '界面与代码字号',
    section: '外观',
    path: '/settings/appearance',
    targetId: 'appearance-font-size',
    keywords: '字号 字体大小 放大 缩小 代码 排版 size px',
  },
  {
    id: 'appearance-reduced-motion',
    title: '减少动态效果',
    section: '外观',
    path: '/settings/appearance',
    targetId: 'appearance-reduced-motion',
    keywords: '动效 动画 过渡 流畅 性能 减少动态 motion animation',
  },

  // 语音
  {
    id: 'transcriber-engine',
    title: '转写引擎 · 语音转文字',
    section: '语音',
    path: '/settings/transcriber',
    targetId: 'transcriber-engine',
    keywords: '音频 语音 转写 转录 识别 字幕 ASR 必剪 快手 DeepSeek Groq Whisper MLX speech transcribe',
  },
  {
    id: 'transcriber-whisper-models',
    title: 'Whisper 本地模型管理',
    section: '语音',
    path: '/settings/transcriber',
    targetId: 'transcriber-whisper-models',
    keywords: 'Whisper Faster MLX 本地 模型 下载 tiny base small medium large-v3',
    localWhisperOnly: true,
  },
  {
    id: 'transcriber-custom-models',
    title: '自定义 Whisper 模型',
    section: '语音',
    path: '/settings/transcriber',
    targetId: 'transcriber-custom-models',
    keywords: '自定义 Whisper 模型 HuggingFace HF repo 本地路径 model.bin',
    localWhisperOnly: true,
  },
  {
    id: 'transcriber-audio-study',
    title: '音频听学 · 语音合成',
    section: '语音',
    path: '/settings/transcriber',
    targetId: 'transcriber-audio-study',
    keywords: '音频 听学 听要点 语音 朗读 播客 TTS 合成 DeepSeek Edge OpenAI voice speech',
  },

  // 视频下载
  {
    id: 'download-credentials',
    title: '平台下载凭据 · Cookie',
    section: '视频下载',
    path: '/settings/download',
    targetId: 'download-credentials',
    keywords: '视频 下载 凭据 登录 Cookie 哔哩哔哩 B站 YouTube 抖音 快手 credential',
  },
  {
    id: 'download-proxy',
    title: '全局网络代理',
    section: '视频下载',
    path: '/settings/download',
    targetId: 'download-proxy',
    keywords: '网络 代理 Proxy HTTP SOCKS 翻墙 科学上网 7890',
  },

  // 连接与集成
  {
    id: 'integrations-extension',
    title: '浏览器扩展 · 免配直连',
    section: '连接与集成',
    path: '/settings/integrations',
    targetId: 'integrations-extension',
    keywords: '浏览器 扩展 插件 Chrome Edge 直连 免配 配对码 白名单 令牌 同步 extension',
  },
  {
    id: 'integrations-mcp',
    title: 'MCP 笔记库接入',
    section: '连接与集成',
    path: '/settings/integrations',
    targetId: 'integrations-mcp',
    keywords: 'MCP 外部 AI 工具 笔记库 客户端 JSON 接入 只读 入队',
  },

  // 存储与维护
  {
    id: 'storage-usage',
    title: '本地空间占用与清理缓存',
    section: '存储与维护',
    path: '/settings/storage',
    targetId: 'storage-usage',
    keywords: '存储 空间 占用 磁盘 清理 临时 缓存 释放 storage cache clean',
  },
  {
    id: 'storage-playback',
    title: '低码率本地视频回看缓存',
    section: '存储与维护',
    path: '/settings/storage',
    targetId: 'storage-playback',
    keywords: '回看 视频 缓存 悬浮 播放 保留时长 容量上限 自动清理 playback',
  },
  {
    id: 'storage-backup',
    title: '整库备份与恢复',
    section: '存储与维护',
    path: '/settings/storage',
    targetId: 'storage-backup',
    keywords: '备份 恢复 导出 导入 迁移 数据 zip backup restore',
  },

  // 关于与状态
  {
    id: 'monitor-services',
    title: '后端服务与 GPU 状态',
    section: '关于与状态',
    path: '/settings/about',
    targetId: 'monitor-services',
    keywords: '运行 状态 后端 FastAPI 端口 GPU CUDA 诊断 monitor health',
  },
  {
    id: 'monitor-dependencies',
    title: '转写与 FFmpeg 依赖状态',
    section: '关于与状态',
    path: '/settings/about',
    targetId: 'monitor-dependencies',
    keywords: 'FFmpeg 转写 依赖 环境 检测 音频 视频 处理 status',
  },
  {
    id: 'about-update',
    title: '版本与检查更新',
    section: '关于与状态',
    path: '/settings/about',
    targetId: 'about-update',
    keywords: '版本 更新 升级 检查 新版本 关于 version update about',
  },
  {
    id: 'about-privacy',
    title: '数据与隐私说明',
    section: '关于与状态',
    path: '/settings/about',
    targetId: 'about-privacy',
    keywords: '数据 隐私 本地 DPAPI 密钥 安全 privacy',
  },
  {
    id: 'about-license',
    title: '项目信息、指南与许可协议',
    section: '关于与状态',
    path: '/settings/about',
    targetId: 'about-license',
    keywords: '项目 介绍 许可 协议 版权 GitHub 开源 仓库 使用指南 更新日志 反馈 license issues',
  },
]

export function getSettingSearchItems(opts: {
  isDesktop: boolean
  isQuickEdition: boolean
  hasLocalWhisper: boolean
}): SettingSearchItem[] {
  return ALL_SETTING_ITEMS.filter(item => {
    if (item.desktopOnly && !opts.isDesktop) return false
    if (item.hideInQuick && opts.isQuickEdition) return false
    if (item.localWhisperOnly && !opts.hasLocalWhisper) return false
    return true
  })
}

export function matchSettingSearchItems(items: SettingSearchItem[], rawQuery: string): SettingSearchItem[] {
  const tokens = rawQuery.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!tokens.length) return []

  const scored: { item: SettingSearchItem; score: number }[] = []
  for (const item of items) {
    const titleLower = item.title.toLowerCase()
    const sectionLower = item.section.toLowerCase()
    const keywordsLower = item.keywords.toLowerCase()
    const haystack = `${titleLower} ${sectionLower} ${keywordsLower}`
    if (!tokens.every(token => haystack.includes(token))) continue

    let score = 0
    for (const token of tokens) {
      if (titleLower === token) score += 100
      else if (titleLower.startsWith(token)) score += 60
      else if (titleLower.includes(token)) score += 40
      else if (keywordsLower.includes(token)) score += 20
      else if (sectionLower.includes(token)) score += 10
    }
    scored.push({ item, score })
  }

  scored.sort((a, b) => b.score - a.score)
  return scored.map(entry => entry.item)
}
