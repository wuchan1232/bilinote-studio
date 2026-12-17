import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const text = path => readFileSync(new URL(path, import.meta.url), 'utf8')
const desktop = text('../src/services/audioStudy.ts')
assert.doesNotMatch(desktop, /[?&](?:x[-_])?(?:studio[-_]|companion[-_])?token\s*=|\/stream\?|searchParams\.(?:set|append)\(['"][^'"]*token/i)
assert.match(desktop, /getStudioAuthHeaders\s*\(/)
assert.match(desktop, /URL\.createObjectURL/)
console.log('check-v010-audio: ok')
