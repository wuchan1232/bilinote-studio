import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

async function loadTs(relPath) {
  const bundled = await build({
    entryPoints: [fileURLToPath(new URL(relPath, import.meta.url))],
    bundle: true,
    write: false,
    platform: 'node',
    format: 'esm',
    logLevel: 'warning',
    external: ['@/utils/request'],
  })
  return import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
}

const image = await loadTs('../src/utils/imageOcclusion.ts')
const deck = await loadTs('../src/utils/flashcardSession.ts')
const box = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 }
assert.deepEqual(image.normalizeDragRect(150, 75, 50, 25, 200, 100), box)
assert.equal(image.normalizeDragRect(0, 0, 99, 99, 0, 100), null)
assert.equal(image.clampOcclusionRect({ ...box, w: 0.019 }), null)
assert.equal(image.clampOcclusionRect({ ...box, y: NaN }), null)
assert.deepEqual(image.clampOcclusionRect({ x: -1, y: 0, w: 3, h: 2 }), { x: 0, y: 0, w: 1, h: 1 })
assert.equal(image.MAX_OCCLUSION_RECTS, 20)
const path = '/api/notes/n1/assets/images/slide.jpg'
const base = 'http://127.0.0.1:8483'
assert.equal(image.localFlashcardPath(base + path + '?studio_token=secret#x', base), path)
for (const raw of ['https://unrelated.invalid' + path, '//bad.invalid' + path, '/api/config', '/api/notes/n/assets/%252e%252e/x', '/static/screenshots/%5Cbad']) {
  assert.equal(image.localFlashcardPath(raw, base), '')
}
const rects = [image.createOcclusionRect(box, 0), image.createOcclusionRect(box, 1)]
const card = { card_key: 'card:1:a', source_kind: 'image_occlusion', occlusions: rects }
const quiz = { card_key: 'quiz:1:b', source_kind: 'wrong_quiz', options: [{ key: 'A', text: '1' }] }
const initial = deck.createInitialFlashcardSession([card, quiz])
const partial = deck.toggleSessionOcclusion(initial, rects[0].id)
assert.equal(partial.flipped, false)
assert.equal(deck.toggleSessionOcclusion(partial, rects[1].id).flipped, true)
assert.equal(image.areAllOcclusionsRevealed(rects, deck.flipFlashcardSession(initial).revealed), true)
assert.equal(deck.advanceSessionAfterRating(initial, 3), initial)
let state = deck.advanceSessionAfterRating(deck.flipFlashcardSession(initial), 1)
assert.equal(deck.currentSessionCard(state), quiz)
state = deck.pickSessionQuizOption(state, 'A')
assert.equal(state.flipped, true)
assert.equal(state.picked, 'A')
state = deck.advanceSessionAfterRating(state, 3)
assert.equal(deck.currentSessionCard(state).card_key, card.card_key)
for (let i = 0; i < 2; i++) state = deck.advanceSessionAfterRating(deck.flipFlashcardSession(state), 1)
assert.equal(state.completedCount, 2)
assert.equal(state.againCount, 3)
assert.equal(state.cards.length, 4)
assert.equal(deck.isFlashcardSessionDone(state), true)
assert.equal(initial.cards.length, 2)
for (const [key, result] of [[' ', 'flip'], ['Spacebar', 'flip'], ['O', 'open_note'], ['Escape', 'close'], ['3', 3]]) {
  assert.equal(deck.mapKeyToFlashcardAction(key, { flipped: true }), result)
  assert.equal(deck.mapKeyToFlashcardAction(key, { flipped: true, ctrlOrMeta: true }), null)
  assert.equal(deck.mapKeyToFlashcardAction(key, { flipped: true, altKey: true }), null)
}
assert.equal(deck.mapKeyToFlashcardAction('1', { flipped: false }), null)
console.log('check-flashcards: ok')
