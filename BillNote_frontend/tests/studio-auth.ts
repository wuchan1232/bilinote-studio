import assert from 'node:assert/strict'
import request from '@/utils/request'
import { noteImageUrl } from '@/utils/noteImageAttachment'
import {
  __setStudioTokenForTest,
  appendStudioToken,
  getStudioAuthHeaders,
  getStudioToken,
  STUDIO_TOKEN_HEADER,
} from '@/utils/studioAuth'

const token = 'a'.repeat(64)
const apiBase = 'http://127.0.0.1:38484/api'
const pageOrigin = 'https://tauri.localhost'

// 1. 非 Tauri 默认环境无感返回空令牌与空头
__setStudioTokenForTest(null)
assert.equal(await getStudioToken(), '')
assert.deepEqual(await getStudioAuthHeaders(), {})
assert.equal(appendStudioToken('/api/jobs/events', '', '/api', 'http://localhost:3015'), '/api/jobs/events')

// 2. 后端受保护路径正确拼接 studio_token，且保留原有 query 不重复添加
assert.equal(
  appendStudioToken(`${apiBase}/jobs/events`, token, apiBase, pageOrigin),
  `${apiBase}/jobs/events?studio_token=${token}`,
)
assert.equal(
  appendStudioToken(`${apiBase}/image_proxy?url=https%3A%2F%2Fexample.com%2Fa.jpg`, token, apiBase, pageOrigin),
  `${apiBase}/image_proxy?url=https%3A%2F%2Fexample.com%2Fa.jpg&studio_token=${token}`,
)
assert.equal(
  appendStudioToken(`${apiBase}/media/task-1?studio_token=${token}`, token, apiBase, pageOrigin),
  `${apiBase}/media/task-1?studio_token=${token}`,
)
assert.equal(
  appendStudioToken('/static/screenshots/shot.png', token, '/api', 'http://localhost:3015'),
  `/static/screenshots/shot.png?studio_token=${token}`,
)
assert.equal(
  appendStudioToken('http://127.0.0.1:38484/uploads/file.png', token, apiBase, pageOrigin),
  `http://127.0.0.1:38484/uploads/file.png?studio_token=${token}`,
)

// 3. 严禁向第三方外链、不同端口或非受保护路径泄露令牌
assert.equal(
  appendStudioToken('https://i0.hdslb.com/bfs/archive/cover.jpg', token, apiBase, pageOrigin),
  'https://i0.hdslb.com/bfs/archive/cover.jpg',
)
assert.equal(
  appendStudioToken('https://evil.example/api/notes', token, apiBase, pageOrigin),
  'https://evil.example/api/notes',
)
assert.equal(
  appendStudioToken('http://127.0.0.1:9999/api/notes', token, apiBase, pageOrigin),
  'http://127.0.0.1:9999/api/notes',
)
assert.equal(
  appendStudioToken('http://127.0.0.1:38484/other/page', token, apiBase, pageOrigin),
  'http://127.0.0.1:38484/other/page',
)

// 4. 带 studio_token 的笔记截图 URL 依然通过 noteImageUrl 校验且 pathname 不含令牌
const tokenizedImg = appendStudioToken(
  'http://127.0.0.1:38484/api/notes/note-1/assets/images/frame.png',
  token,
  apiBase,
  pageOrigin,
)
const parsedImg = noteImageUrl(tokenizedImg, 'note-1', apiBase, pageOrigin)
assert.equal(parsedImg.pathname, '/api/notes/note-1/assets/images/frame.png')
assert.equal(parsedImg.searchParams.get('studio_token'), token)

// 5. axios 请求拦截器自动写入 X-Studio-Token
__setStudioTokenForTest(token)
assert.deepEqual(await getStudioAuthHeaders(), { [STUDIO_TOKEN_HEADER]: token })

let capturedHeader: unknown = null
const originalAdapter = request.defaults.adapter
try {
  request.defaults.adapter = async config => {
    const headers = config.headers as { get?: (name: string) => unknown } & Record<string, unknown>
    capturedHeader = typeof headers?.get === 'function' ? headers.get(STUDIO_TOKEN_HEADER) : headers?.[STUDIO_TOKEN_HEADER]
    return {
      data: { code: 0, msg: 'ok', data: { ok: true } },
      status: 200,
      statusText: 'OK',
      headers: {},
      config,
    }
  }
  const data = await request.get('/notes', { suppressToast: true })
  assert.deepEqual(data, { ok: true })
  assert.equal(capturedHeader, token)
} finally {
  request.defaults.adapter = originalAdapter
  __setStudioTokenForTest(null)
}

console.log('PASS studio auth: token scoping, no third-party leakage, note image compatibility, axios header injection')
