import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const { build } = createRequire(require.resolve('vite/package.json'))('esbuild')

const load = async relative => {
  const bundled = await build({
    entryPoints: [fileURLToPath(new URL(relative, import.meta.url))],
    bundle: true,
    write: false,
    platform: 'node',
    format: 'esm',
    logLevel: 'warning',
  })
  return import(`data:text/javascript;base64,${Buffer.from(bundled.outputFiles[0].text).toString('base64')}`)
}

const settings = await load('../src/utils/integrationSettings.ts')
const exporter = await load('../src/utils/structuredExport.ts')

const memoryStorage = (initial = {}) => {
  const data = new Map(Object.entries(initial))
  return { getItem: key => (data.has(key) ? data.get(key) : null), setItem: (key, value) => data.set(key, String(value)) }
}

// 1. 设置：默认值、坏数据回退、类型不对的字段回退、写入后读回
{
  const { DEFAULT_INTEGRATION_SETTINGS, INTEGRATION_SETTINGS_STORAGE_KEY, readIntegrationSettings, writeIntegrationSettings, normalizeIntegrationSettings } = settings
  assert.deepEqual(readIntegrationSettings(null), DEFAULT_INTEGRATION_SETTINGS)
  assert.deepEqual(readIntegrationSettings(memoryStorage({ [INTEGRATION_SETTINGS_STORAGE_KEY]: '{bad' })), DEFAULT_INTEGRATION_SETTINGS)
  assert.deepEqual(
    normalizeIntegrationSettings({ obsidianVaultPath: 42, obsidianSubfolder: '', ankiDeck: '复习' }),
    { obsidianVaultPath: '', obsidianSubfolder: '', ankiDeck: '复习' },
  )
  const storage = memoryStorage()
  writeIntegrationSettings({ obsidianVaultPath: 'D:\\Vault', obsidianSubfolder: 'BiliNote/视频', ankiDeck: 'B' }, storage)
  assert.deepEqual(readIntegrationSettings(storage), { obsidianVaultPath: 'D:\\Vault', obsidianSubfolder: 'BiliNote/视频', ankiDeck: 'B' })
}

// 2. 推送结果文案
{
  const { describeAnkiPush } = settings
  assert.equal(describeAnkiPush({ added: 3, duplicates: 0, failed: 0, deck: 'BiliNote' }), '已推送 3 张到「BiliNote」')
  assert.equal(
    describeAnkiPush({ added: 1, duplicates: 2, failed: 1, deck: 'D' }),
    '已推送 1 张到「D」，2 张已存在，已跳过，1 张失败',
  )
}

// 3. 闪卡：与 TSV 导出同源，字段已转义、标签为数组
{
  const { buildAnkiCards, renderAnkiTsv } = exporter
  const doc = {
    schema_version: 1,
    title: '连接 池',
    sections: [
      {
        id: 's1',
        title: '原理',
        quiz: { full_question: '为什么\t要<池>？', options: [{ key: 'A', text: '省连接' }], correct_key: 'A', explanation: '复用 & 限流' },
        annotations: [
          { id: 'a1', kind: 'pit', short_hint: '别忘了归还', full_detail: '泄漏会\n耗尽', timestamp_label: '01:02' },
          { id: 'a2', kind: 'tip', short_hint: '不是避坑', full_detail: '' },
        ],
      },
    ],
  }
  const cards = buildAnkiCards(doc, '备用')
  assert.equal(cards.length, 2)
  assert.deepEqual(cards[0].tags, ['BiliNote::连接_池', 'BiliNote::Quiz'])
  assert.ok(cards[0].front.includes('&lt;池&gt;'))
  assert.ok(!cards[0].front.includes('\t'))
  assert.ok(cards[0].back.includes('复用 &amp; 限流'))
  assert.equal(cards[1].back, '泄漏会<br>耗尽<br>原片时间点：01:02')
  assert.deepEqual(buildAnkiCards(null, 'x'), [])

  const tsv = renderAnkiTsv(doc, '备用')
  assert.equal(tsv.cardCount, 2)
  const lines = tsv.content.slice(1).trim().split('\n')
  assert.equal(lines[0], [cards[0].front, cards[0].back, cards[0].tags.join(' ')].join('\t'))
}

console.log('export integrations checks passed')
