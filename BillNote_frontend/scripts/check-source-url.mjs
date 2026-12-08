import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const bundled = await build({
  entryPoints: [fileURLToPath(new URL('../src/utils/sourceUrl.ts', import.meta.url))],
  bundle: true,
  write: false,
  platform: 'node',
  format: 'esm',
  logLevel: 'warning',
})
const {
  cleanExtractedUrl,
  extractShareInput,
  inferPlatform,
  isDocumentSourceName,
  LINK_PLATFORMS,
  looksLikeCollectionUrl,
  normalizeSubmissionSource,
  shouldBlockUrlEnterKey,
} = await import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)

// 1. X / Twitter / 镜像 / 短链识别与规范化
assert.equal(inferPlatform('https://x.com/karpathy/status/1894099637218545984?s=20&t=abc'), 'x')
assert.equal(inferPlatform('https://twitter.com/OpenAI/status/1758192957386342435'), 'x')
assert.equal(inferPlatform('https://mobile.twitter.com/a/statuses/123456'), 'x')
assert.equal(inferPlatform('https://fxtwitter.com/karpathy/status/1894099637218545984'), 'x')
assert.equal(inferPlatform('https://vxtwitter.com/karpathy/status/1894099637218545984'), 'x')
assert.equal(inferPlatform('https://fixupx.com/karpathy/article/1894099637218545999'), 'x')
assert.equal(inferPlatform('https://t.co/AbCdEf1234'), 'x')

assert.equal(
  cleanExtractedUrl('https://twitter.com/karpathy/status/1894099637218545984?s=20&t=xyz&ref_src=twsrc'),
  'https://x.com/karpathy/status/1894099637218545984',
)
assert.equal(
  cleanExtractedUrl('https://fxtwitter.com/karpathy/status/1894099637218545984/?s=46&t=999'),
  'https://x.com/karpathy/status/1894099637218545984',
)

// 2. YouTube ?t= 参数必须保留，不被 X 清洗规则误删
const ytCleaned = cleanExtractedUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=125s&si=abc')
assert.ok(ytCleaned.includes('t=125s'), `YouTube t= should be preserved, got ${ytCleaned}`)
assert.ok(!ytCleaned.includes('si='), `YouTube si= should be stripped, got ${ytCleaned}`)

// 3. 分享文案提取与平台联动
const shared = extractShareInput('推荐这篇帖子 https://twitter.com/OpenAI/status/1758192957386342435?s=20&t=abc，值得收藏！')
assert.equal(shared.platform, 'x')
assert.equal(shared.url, 'https://x.com/OpenAI/status/1758192957386342435')
assert.equal(shared.extracted, true)

// 4. X / 小宇宙 / 网页链接不误触发合集解析
assert.equal(looksLikeCollectionUrl('https://x.com/i/lists/123456'), false)
assert.equal(looksLikeCollectionUrl('https://www.bilibili.com/video/BV1xx411c7mD?p=2'), true)
assert.ok(LINK_PLATFORMS.some(p => p.value === 'x' && p.label === 'X (Twitter)'))
assert.ok(LINK_PLATFORMS.some(p => p.value === 'xiaoyuzhou' && p.label === '小宇宙播客'))
assert.ok(LINK_PLATFORMS.some(p => p.value === 'web' && p.label === '网页文章'))

// 5. 小宇宙播客与通用网页文章识别 + 私有地址拦截
assert.equal(inferPlatform('https://www.xiaoyuzhoufm.com/episode/67a1b2c3d4e5f6a7b8c9d0e1?s=eyJ1IjoiIn0'), 'xiaoyuzhou')
assert.equal(
  cleanExtractedUrl('https://m.xiaoyuzhoufm.com/episode/67a1b2c3d4e5f6a7b8c9d0e1?utm_source=share'),
  'https://www.xiaoyuzhoufm.com/episode/67a1b2c3d4e5f6a7b8c9d0e1',
)
assert.equal(inferPlatform('https://mp.weixin.qq.com/s/abcdef123456'), 'web')
assert.equal(inferPlatform('https://github.com/fastapi/fastapi'), 'web')
assert.equal(inferPlatform('http://127.0.0.1:8080/admin'), null)
assert.equal(inferPlatform('http://localhost:3000/test'), null)
assert.equal(looksLikeCollectionUrl('https://docs.example.com/guide?p=2'), false)

// 6. 本地文档扩展名识别
assert.equal(isDocumentSourceName('guide.pdf'), true)
assert.equal(isDocumentSourceName('README.md'), true)
assert.equal(isDocumentSourceName('notes.markdown'), true)
assert.equal(isDocumentSourceName('draft.txt'), true)
assert.equal(isDocumentSourceName('lesson.mp4'), false)

// 7. 无 blur 直接提交（Enter / 键盘提交）：分享文案、裸 BV 号、本地路径语义与中文 IME 组合防护
const submitShare = normalizeSubmissionSource(
  '【精选教程】https://www.bilibili.com/video/BV1xx411c7mD?spm_id_from=333.999，强烈推荐！',
  'youtube',
)
assert.equal(submitShare.url, 'https://www.bilibili.com/video/BV1xx411c7mD')
assert.equal(submitShare.platform, 'bilibili')
assert.equal(submitShare.extracted, true)

const submitBareBv = normalizeSubmissionSource('  BV1xx411c7mD  ', 'youtube')
assert.equal(submitBareBv.url, 'https://www.bilibili.com/video/BV1xx411c7mD')
assert.equal(submitBareBv.platform, 'bilibili')
assert.equal(submitBareBv.extracted, true)

const submitSchemeless = normalizeSubmissionSource('www.youtube.com/watch?v=dQw4w9WgXcQ', 'youtube')
assert.equal(submitSchemeless.url, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
assert.equal(submitSchemeless.platform, 'youtube')

const submitLocal = normalizeSubmissionSource('  C:\\Videos\\demo_lesson.mp4  ', 'local')
assert.equal(submitLocal.url, 'C:\\Videos\\demo_lesson.mp4')
assert.equal(submitLocal.platform, 'local')
assert.equal(submitLocal.extracted, false)

assert.equal(shouldBlockUrlEnterKey({ key: 'Enter', isComposing: true, keyCode: 13 }), true)
assert.equal(shouldBlockUrlEnterKey({ key: 'Enter', isComposing: false, keyCode: 229 }), true)
assert.equal(shouldBlockUrlEnterKey({ key: 'Enter', isComposing: false, keyCode: 13 }), false)
assert.equal(shouldBlockUrlEnterKey({ key: 'a', isComposing: true, keyCode: 229 }), false)

console.log('sourceUrl: X, Xiaoyuzhou, Web article, local document, YouTube t= preservation, and no-blur/IME submission checks passed')
