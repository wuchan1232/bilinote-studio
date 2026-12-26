import { useEffect, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import type { AudioMeta } from '@/store/taskStore'
import { appendStudioToken } from '@/utils/studioAuth'
import { formatNoteTime } from '@/utils/versionLabel'

interface VideoBannerProps {
  audioMeta?: AudioMeta
  videoUrl?: string
  modelName?: string
  styleLabel?: string
  createdAt?: string | Date
}

/** 平台 label 映射 */
const platformLabel: Record<string, string> = {
  bilibili: '哔哩哔哩',
  youtube: 'YouTube',
  x: 'X (Twitter)',
  xiaoyuzhou: '小宇宙播客',
  web: '网页文章',
  kuaishou: '快手',
  douyin: '抖音',
  xiaohongshu: '小红书',
  local: '本地文件',
  overview: '课程总览',
}

export default function VideoBanner({ audioMeta, videoUrl, modelName, styleLabel, createdAt }: VideoBannerProps) {
  const rawCover = audioMeta?.cover_url
  // 通过后端代理加载外链封面；已本地化的 /static 或 /uploads 路径直接访问
  const apiBase = String(import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '')
  const apiOrigin = apiBase.replace(/\/api$/i, '')
  const rawCoverUrl = rawCover
    ? (audioMeta?.platform === 'local'
      // 本地封面记录了生成时的端口，恢复到另一安装后端口可能不同
      ? rawCover.replace(/^https?:\/\/(?:localhost|127\.0\.0\.1)(?::\d+)?(?=\/static\/)/i, apiOrigin)
      : rawCover.startsWith('/')
        ? `${apiOrigin}${rawCover}`
        : `${apiBase}/image_proxy?url=${encodeURIComponent(rawCover)}`)
    : ''
  const coverUrl = rawCoverUrl ? appendStudioToken(rawCoverUrl, undefined, apiBase) : ''
  const title = audioMeta?.title
  const uploader = typeof audioMeta?.raw_info?.uploader === 'string' ? audioMeta.raw_info.uploader : ''
  const isDocument = Boolean(audioMeta?.raw_info?.is_document)
  const platform = audioMeta
    ? (audioMeta.platform === 'local' && isDocument ? '本地文档' : (platformLabel[audioMeta.platform] || audioMeta.platform || ''))
    : ''
  const originalUrl = videoUrl || (typeof audioMeta?.raw_info?.webpage_url === 'string' ? audioMeta.raw_info.webpage_url : '')
  const hasExternalLink = /^https?:\/\//i.test(originalUrl)
  const isTextPost = audioMeta?.raw_info?.media_kind === 'text_post'
  const isAudioOnly = audioMeta?.raw_info?.media_kind === 'audio'
  const sourceLinkLabel = audioMeta?.platform === 'web'
    ? '原文'
    : isTextPost
      ? '原帖'
      : isAudioOnly
        ? '原音频'
        : '原视频'
  const timeText = formatNoteTime(createdAt)
  const uploaderText = uploader && uploader !== platform ? uploader : ''
  const metaText = [uploaderText, platform, modelName, styleLabel, timeText].filter(Boolean).join(' · ')
  const [failedCoverUrl, setFailedCoverUrl] = useState('')
  useEffect(() => {
    setFailedCoverUrl('')
  }, [coverUrl])
  // Old local notes may still carry a black first-frame cover.
  const showCover = Boolean(coverUrl) && failedCoverUrl !== coverUrl && (audioMeta?.platform !== 'local' || audioMeta?.raw_info?.cover_strategy === 'ten-percent')

  if (!metaText && !hasExternalLink && !showCover) return null

  return (
    <div className="video-source-row">
      {showCover && (
        <img
          src={coverUrl}
          alt=""
          width={112}
          height={63}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          data-restore-ignore="true"
          onError={() => setFailedCoverUrl(coverUrl)}
        />
      )}
      <span className="video-source-text">
        {title && <strong title={title}>{title}</strong>}
        <span title={metaText}>{metaText}</span>
      </span>
      {hasExternalLink && (
        <a href={originalUrl} target="_blank" rel="noopener noreferrer" className="video-source-link">
          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          <span>{sourceLinkLabel}</span>
        </a>
      )}
    </div>
  )
}
