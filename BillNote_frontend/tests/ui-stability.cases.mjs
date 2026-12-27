// 由 scripts/check-ui-stability.mjs 运行。page 的方法见该脚本的 openPage。
const spread = values => Math.max(...values) - Math.min(...values)
const mapButton = '.topbar-mode [aria-label="思维导图"]'
const textButton = '.topbar-mode button:first-of-type'
const openMindmap = async page => { await page.click(mapButton); await page.waitFor('.mindmap-canvas .markmap-node'); await page.sleep(500) }
/** 点击导图里的文字或圆点，返回圆点中心 */
const mindmapNode = (page, text, part = 'circle') => page.evaluate((name, selector) => {
  const group = [...document.querySelectorAll('.mindmap-canvas .markmap-node')].find(item => item.querySelector('.mm-text').textContent.includes(name))
  const r = group.querySelector(selector).getBoundingClientRect()
  return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2)]
}, text, part)
/** 在左侧列表里点开一篇笔记 */
const openNote = async (page, title) => {
  await page.waitFor('.structured-note-shell, .markdown-body')
  await page.clickAt(...await page.evaluate(name => {
    const r = [...document.querySelectorAll('span')].find(item => item.textContent.startsWith(name)).getBoundingClientRect()
    return [r.left + 20, r.top + r.height / 2]
  }, title))
}
const chatButton = '.workspace-topbar-btn[aria-label="AI 问答"]'

export const cases = [
  {
    id: 'dock-scroll',
    title: '从题目打开问答后工作区不横向滚动',
    async run(page, assert) {
      const scrollLeft = () => page.evaluate(() => document.querySelector('.workspace-body').scrollLeft)
      await page.click(chatButton)
      await page.sleep(800)
      await page.click(chatButton)
      await page.sleep(600)
      await page.click('.quiz-mini-layer')
      await page.sleep(500)
      await page.click('.quiz-opt')
      await page.sleep(400)
      const seen = await page.record(() => document.querySelector('.workspace-body').scrollLeft, () => page.click('.ask-pill'))
      assert.deepEqual(seen, [0], `打开过程中的横向滚动：${seen}`)
      // 面板按需载入，机器忙时会晚一点
      await page.waitFor('.workspace-body textarea:focus')
      await page.evaluate(() => { document.querySelector('.workspace-body').scrollLeft = 12 })
      assert.equal(await scrollLeft(), 0, '工作区不应能被程序横向滚动')
    },
  },
  {
    id: 'plan-card',
    title: '执行和撤销计划时卡片留在原位',
    async run(page, assert) {
      await page.click('[aria-label="知识助手"]')
      await page.click('.organizer-composer textarea')
      await page.type('把默认文件夹的笔记归档')
      await page.key('Enter')
      await page.waitFor('.organizer-plan')
      await page.sleep(900)
      for (const label of ['确认执行', '撤销这次操作']) {
        await page.evaluate(() => document.querySelector('.organizer-plan').scrollIntoView({ block: 'nearest' }))
        await page.sleep(300)
        const target = await page.evaluate(text => {
          const card = document.querySelector('.organizer-plan')
          card.dataset.probe = text
          const button = [...card.querySelectorAll('button')].find(item => item.textContent.includes(text))
          const r = button?.getBoundingClientRect()
          return r && [r.left + r.width / 2, r.top + r.height / 2]
        }, label)
        assert.ok(target, `找不到按钮：${label}`)
        const tops = await page.record(
          () => { const card = document.querySelector('.organizer-plan'); return card && Math.round(card.getBoundingClientRect().top) },
          () => page.clickAt(...target), 1600)
        assert.ok(!tops.includes(null) && spread(tops) <= 2, `${label}：卡片纵向位置 ${tops}`)
        assert.equal(await page.evaluate(() => document.querySelector('.organizer-plan').dataset.probe), label, `${label}：卡片被重建`)
      }
    },
  },
  {
    id: 'review-badge',
    title: '切换笔记时复习数不消失、工具栏不移动',
    async run(page, assert) {
      await page.waitFor('.workspace-rail-badge[data-visible=true]')
      // 逐次提交检查，一帧以内的消失也能发现
      await page.evaluate(() => {
        window.__missing = 0
        new MutationObserver(() => { if (!document.querySelector('.workspace-rail-badge[data-visible=true]')) window.__missing += 1 })
          .observe(document.body, { childList: true, subtree: true })
      })
      const lefts = await page.record(
        () => document.querySelector('.workspace-topbar-btn[aria-label="原文参照"]')?.getBoundingClientRect().left ?? null,
        () => page.click('[data-note-select][aria-current]:not([aria-current=true]), [data-note-select]:not([aria-current])'))
      assert.equal(await page.evaluate(() => window.__missing), 0, '复习数曾经消失')
      assert.ok(!lefts.includes(null) && spread(lefts) <= 1, `工具栏按钮位置 ${lefts}`)
    },
  },
  {
    id: 'review-dialog',
    title: '复习窗口切换标签时高度不变',
    async run(page, assert) {
      await page.click('.workspace-rail [aria-label^="今日复习"]')
      await page.waitFor('.review-bank-dialog')
      await page.sleep(700)
      const count = await page.evaluate(() => document.querySelectorAll('.review-bank-dialog [role=tab]').length)
      assert.ok(count >= 3, '复习窗口应有多个标签')
      for (let index = count - 1; index >= 0; index -= 1) {
        const boxes = await page.record(
          () => { const r = document.querySelector('.review-bank-dialog').getBoundingClientRect(); return [Math.round(r.top), Math.round(r.height)] },
          () => page.evaluate(i => {
            const tab = document.querySelectorAll('.review-bank-dialog [role=tab]')[i]
            tab.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }))
            tab.click()
          }, index), 500)
        assert.equal(boxes.length, 1, `第 ${index + 1} 个标签：[top, height] ${JSON.stringify(boxes)}`)
      }
    },
  },
  {
    id: 'quiz-width',
    title: '题目胶囊在切换界面、切换笔记时宽度不变',
    async run(page, assert) {
      const width = () => { const e = document.querySelector('.morph-quiz'); return e?.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' ? Math.round(e.getBoundingClientRect().width) : null }
      await page.waitFor('.morph-quiz')
      await page.sleep(500)
      const base = await page.evaluate(width)
      await page.click('[aria-label="知识助手"]')
      await page.sleep(700)
      const back = (await page.record(width, () => page.click('[aria-label*="笔记库"]'))).filter(value => value !== null)
      assert.ok(back.every(value => Math.abs(value - base) <= 1), `从知识助手返回：${back}，应为 ${base}`)
      await page.click('[data-note-select]:not([aria-current])')
      await page.sleep(700)
      const next = (await page.record(width, () => page.click('[data-note-select]:not([aria-current])'))).filter(value => value !== null)
      assert.ok(next.every(value => value >= 60), `切换笔记：${next}`)
    },
  },
  {
    id: 'quiz-narrow',
    title: '窄窗口开关问答时题目胶囊不收缩再展开',
    width: 900,
    height: 850,
    async run(page, assert) {
      const width = () => { const e = document.querySelector('.morph-quiz'); return e?.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' ? Math.round(e.getBoundingClientRect().width) : null }
      await page.waitFor('.morph-quiz')
      await page.sleep(500)
      const base = await page.evaluate(width)
      for (const step of ['打开', '关闭']) {
        const widths = (await page.record(width, () => page.click(chatButton))).filter(value => value !== null)
        assert.ok(widths.every(value => value >= base * 0.6), `${step}问答：${widths}，原宽 ${base}`)
      }
    },
  },
  {
    id: 'note-row',
    title: '笔记行高亮区域内都能打开笔记',
    async run(page, assert) {
      const misses = await page.evaluate(() => {
        const row = document.querySelector('[data-note-current=false]')
        const r = row.getBoundingClientRect()
        const missed = []
        for (let x = r.left + 2; x < r.right; x += 6) for (let y = r.top + 2; y < r.bottom; y += 4) {
          const hit = document.elementFromPoint(x, y)
          if (row.contains(hit) && !hit.closest('button')) missed.push([Math.round(x - r.left), Math.round(y - r.top)])
        }
        return missed
      })
      assert.deepEqual(misses.slice(0, 5), [], `${misses.length} 个采样点点击无效`)
      const [x, y, title] = await page.evaluate(() => {
        const row = document.querySelector('[data-note-current=false]')
        const r = row.getBoundingClientRect()
        return [r.left + r.width / 2, r.bottom - 3, row.querySelector('[data-note-select]').title]
      })
      await page.clickAt(x, y)
      await page.sleep(500)
      assert.equal(await page.evaluate(() => document.querySelector('[data-note-select][aria-current=true]')?.title), title)
    },
  },
  {
    id: 'concept-panel',
    title: '展开的关联选项不被题目盖住',
    async run(page, assert) {
      await page.waitFor('.reader-concept-chips button')
      // 只留第一节，模拟“笔记末尾就是自测题”
      await page.evaluate(() => {
        [...document.querySelectorAll('.note-section')].slice(1).forEach(item => { item.style.display = 'none' })
        const viewport = document.querySelector('.reader-viewport')
        viewport.scrollTop = viewport.scrollHeight
      })
      await page.sleep(400)
      await page.click('.reader-concept-chips button')
      await page.waitFor('.reader-concept-panel')
      await page.sleep(400)
      const [overlaps, covered] = await page.evaluate(() => {
        const panel = document.querySelector('.reader-concept-panel').getBoundingClientRect()
        const hits = [...document.querySelectorAll('.morph-quiz')].map(item => item.getBoundingClientRect())
          .map(q => ({ left: Math.max(q.left, panel.left), right: Math.min(q.right, panel.right), top: Math.max(q.top, panel.top), bottom: Math.min(q.bottom, panel.bottom) }))
          .filter(r => r.right - r.left > 4 && r.bottom - r.top > 4)
        return [hits.length, hits.filter(r => document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2)?.closest('.morph-quiz')).length]
      })
      assert.ok(overlaps > 0, '用例应让面板与题目重叠')
      assert.equal(covered, 0, '题目盖住了关联面板')
    },
  },
  {
    id: 'quiz-select',
    title: '题目文字不可选中，正文仍可选中',
    async run(page, assert) {
      await page.click('.quiz-mini-layer')
      await page.sleep(500)
      await page.click('.quiz-opt')
      await page.sleep(500)
      const selectable = await page.evaluate(() => ['.mini-text', '.quiz-q', '.opt-key', '.opt-text', '.ans-explain', '.ask-pill span', '.quiz-reset']
        .filter(selector => getComputedStyle(document.querySelector(selector)).userSelect !== 'none'))
      assert.deepEqual(selectable, [], '仍可选中')
      assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector('.note-section p')).userSelect), 'text')
    },
  },
  {
    id: 'delete-row',
    title: '彻底删除按钮占满菜单一行',
    async run(page, assert) {
      await page.evaluate(() => [...document.querySelectorAll('.workspace-library button')].find(item => item.textContent.trim() === '归档区').click())
      await page.sleep(400)
      await page.click('[aria-label^="笔记操作"]')
      await page.waitFor('[role=menu]')
      const [button, line] = await page.evaluate(() => {
        const item = [...document.querySelectorAll('[role=menu] button')].find(element => element.textContent.includes('彻底删除'))
        return [item.getBoundingClientRect().width, item.parentElement.getBoundingClientRect().width]
      })
      assert.ok(Math.abs(button - line) <= 1, `按钮宽 ${button}，整行宽 ${line}`)
    },
  },
  {
    id: 'select-single',
    title: '点第二个下拉时第一个关闭、第二个打开',
    async run(page, assert) {
      const opened = () => page.evaluate(() => [...document.querySelectorAll('[data-slot=select-trigger][data-state=open]')].map(item => item.getAttribute('aria-label')))
      await page.click('[aria-label="筛选与排序"]')
      await page.sleep(500)
      for (const label of ['任务状态筛选', '阅读状态筛选', '任务状态筛选']) {
        await page.click(`[aria-label="${label}"]`)
        await page.sleep(400)
        assert.deepEqual(await opened(), [label])
        assert.equal(await page.evaluate(() => document.querySelectorAll('[data-slot=select-content]').length), 1, '同时存在多个下拉菜单')
      }
      await page.key('Escape')
      await page.sleep(300)
      assert.deepEqual(await opened(), [])
    },
  },
  {
    id: 'batch-notes',
    title: '批量归档、恢复和彻底删除',
    async run(page, assert) {
      const rows = () => page.evaluate(() => [...document.querySelectorAll('[data-note-select]')].map(item => item.title))
      const press = (scope, text) => page.evaluate((selector, label) => {
        const button = [...document.querySelectorAll(`${selector} button`)].find(item => item.textContent.trim() === label)
        if (!button || button.disabled) throw new Error(`按钮不可用：${label}`)
        button.click()
      }, scope, text)
      const pick = async count => {
        for (let i = 0; i < count; i += 1) await page.click('[aria-label^="选择："]')
      }
      const before = await rows()
      await pick(2)
      await press('.workspace-library', '归档')
      await page.sleep(700)
      assert.deepEqual(await rows(), before.slice(2), '归档后应离开正常列表')
      await press('.workspace-library', '归档区')
      await page.sleep(400)
      const archived = await rows()
      assert.ok(before.slice(0, 2).every(title => archived.includes(title)), `归档区：${archived}`)
      await press('.workspace-library', '全选')
      await press('.workspace-library', '恢复')
      await page.sleep(700)
      assert.deepEqual(await rows(), [], '恢复后归档区应为空')
      await press('.workspace-library', '正常笔记')
      await page.sleep(400)
      assert.ok(before.every(title => title), before.join())
      const restored = await rows()
      // 正在阅读的笔记也在删除之列：阅读区只应切换一次
      await page.click('[data-note-select]')
      await page.sleep(500)
      await pick(2)
      await press('.workspace-library', '彻底删除')
      await page.waitFor('[role=dialog]')
      const text = await page.evaluate(() => document.querySelector('[role=dialog]').textContent)
      assert.match(text, /2 篇/)
      assert.match(text, /不可恢复/)
      const titles = await page.record(() => document.querySelector('.workspace-tab-label.is-active')?.textContent ?? null, () => press('[role=dialog]', '彻底删除'), 1200)
      assert.deepEqual(await rows(), restored.slice(2))
      assert.ok(titles.length <= 2, `阅读区依次显示：${titles}`)
      assert.equal(await page.evaluate(() => document.querySelectorAll('[role=dialog]').length), 0, '完成后应关闭确认框')
    },
  },
  {
    id: 'row-menu',
    title: '右键笔记在指针处打开操作菜单',
    async run(page, assert) {
      const target = index => page.evaluate(i => {
        const r = document.querySelectorAll('[data-note-current]')[i].getBoundingClientRect()
        return [r.left + 60, r.top + r.height / 2]
      }, index)
      // 菜单向下展开，第二次点它上方的行
      for (const index of [3, 1]) {
        const [x, y] = await target(index)
        await page.clickAt(x, y, 'right')
        await page.waitFor('[role=menu]', 2000)
        const [count, left, top, label, title, items] = await page.evaluate(i => {
          const menu = document.querySelector('[role=menu]')
          const r = menu.getBoundingClientRect()
          return [document.querySelectorAll('[role=menu]').length, r.left, r.top, menu.getAttribute('aria-label'), document.querySelectorAll('[data-note-select]')[i].title, menu.textContent]
        }, index)
        assert.equal(count, 1)
        assert.ok(label.endsWith(title), `${label} / ${title}`)
        assert.ok(Math.abs(left - x) <= 4 && Math.abs(top - y) <= 4, `菜单在 ${left},${top}，指针在 ${x},${y}`)
        assert.match(items, /归档/)
        assert.match(items, /彻底删除/)
      }
      await page.key('Escape')
      await page.sleep(200)
      assert.equal(await page.evaluate(() => document.querySelectorAll('[role=menu]').length), 0)
    },
  },
  {
    id: 'note-switch',
    title: '切换笔记时列表先响应，已打开的问答保持打开',
    async run(page, assert) {
      await page.click(chatButton)
      await page.sleep(900)
      const seen = await page.record(() => {
        const panel = document.querySelector('[data-reading-chat-panel]')
        return [document.querySelector('[data-note-select][aria-current=true]')?.title ?? null, document.querySelector('.workspace-tab-label.is-active')?.textContent ?? null, Boolean(panel) && !panel.inert, panel ? Math.round(panel.getBoundingClientRect().width) : 0, document.body.textContent.includes('正在加载正文')]
      }, () => page.click('[data-note-select]:not([aria-current=true])'), 1200)
      assert.ok(seen.every(item => item[2]), '问答面板曾经关闭')
      assert.ok(spread(seen.map(item => item[3])) <= 1, `面板宽度 ${seen.map(item => item[3])}`)
      assert.ok(seen.some(([row, title]) => row && row !== title), '列表高亮应先于正文切换')
      assert.equal(seen.at(-1)[0], seen.at(-1)[1])
      assert.ok(!seen.some(item => item[4]), '出现过“正在加载正文…”')
    },
  },
  {
    id: 'video-results',
    title: '搜索视频默认显示 3 条，选中后才显示生成选项',
    async run(page, assert) {
      const visible = () => page.evaluate(() => document.querySelectorAll('.video-cand-card').length)
      const footer = () => page.evaluate(() => {
        const r = document.querySelector('.video-candidates-footer')?.getBoundingClientRect()
        const area = document.querySelector('.organizer-thread').getBoundingClientRect()
        return r ? r.bottom <= area.bottom + 1 && r.height > 0 : null
      })
      await page.click('[aria-label="知识助手"]')
      await page.click('.organizer-composer textarea')
      await page.type('搜索数据库连接池视频')
      await page.key('Enter')
      await page.waitFor('.video-candidates-panel')
      await page.sleep(900)
      assert.equal(await visible(), 3)
      assert.equal(await footer(), null, '未选中时不应显示生成选项')
      const height = await page.evaluate(() => document.querySelector('.video-candidates-panel').getBoundingClientRect().height)
      assert.ok(height <= 340, `默认高度 ${height}`)
      await page.click('.video-cand-checkbox')
      await page.sleep(400)
      assert.equal(await footer(), true, '生成选项应在视野内')
      await page.click('.video-candidates-more')
      await page.sleep(300)
      assert.equal(await visible(), 8)
      await page.click('.video-cand-card:nth-child(6) .video-cand-checkbox')
      await page.click('.video-candidates-more')
      await page.sleep(300)
      assert.equal(await visible(), 4, '收起后仍显示已选中的视频')
    },
  },
  {
    id: 'save-note',
    title: '存为新笔记只在有内容的回复上、悬停时出现',
    async run(page, assert) {
      await page.click('[aria-label="知识助手"]')
      for (const text of ['先解释归档，不执行', '总结连接池笔记的要点']) {
        await page.click('.organizer-composer textarea')
        await page.type(text)
        await page.key('Enter')
        await page.sleep(900)
      }
      const buttons = await page.evaluate(() => [...document.querySelectorAll('.organizer-message--assistant')].map(item => item.querySelectorAll('.organizer-save-note-btn').length))
      assert.deepEqual(buttons, [0, 1])
      const opacity = () => page.evaluate(() => Number(getComputedStyle(document.querySelector('.organizer-message-actions')).opacity))
      await page.clickAt(700, 20)
      await page.sleep(300)
      assert.equal(await opacity(), 0, '未悬停时应隐藏')
      const [x, y] = await page.evaluate(() => {
        const r = [...document.querySelectorAll('.organizer-message--assistant')].at(-1).getBoundingClientRect()
        return [r.left + 40, r.top + 20]
      })
      await page.clickAt(x, y)
      await page.sleep(400)
      assert.equal(await opacity(), 1, '悬停时应显示')
    },
  },
  {
    id: 'source-bar',
    title: '来源栏封面和文字垂直居中，并与正文左对齐',
    async run(page, assert) {
      await page.waitFor('.video-source-row img')
      const centers = await page.evaluate(() => ['.video-source-row', '.video-source-row img', '.video-source-text'].map(selector => {
        const r = document.querySelector(selector).getBoundingClientRect()
        return { width: r.width, height: r.height, center: r.top + r.height / 2 }
      }))
      assert.ok(centers[1].width >= 88 && centers[0].height >= 60, JSON.stringify(centers))
      assert.ok(spread(centers.map(item => item.center)) <= 1.5, JSON.stringify(centers))
      const lefts = await page.evaluate(() => ['.video-source-row img', '[data-note-heading]'].map(selector => document.querySelector(selector).getBoundingClientRect().left))
      assert.ok(spread(lefts) <= 2, `封面与正文左边缘 ${lefts}`)
    },
  },
  ...[1440, 560].map(width => ({
    id: `settings-return-${width}`,
    title: `设置顶部的返回按钮（${width} 宽）`,
    width,
    async run(page, assert) {
      await page.evaluate(() => document.querySelector('[aria-label="设置"]').click())
      await page.waitFor('.settings-return')
      await page.sleep(400)
      const [button, title] = await page.evaluate(() => ['.settings-return', '.settings-menu h1'].map(selector => document.querySelector(selector).getBoundingClientRect().toJSON()))
      assert.ok(button.top <= title.bottom && button.height >= 28, JSON.stringify([button, title]))
      await page.click('.settings-return')
      await page.sleep(500)
      assert.equal(await page.evaluate(() => Boolean(document.querySelector('.settings-shell')?.getClientRects().length)), false)
    },
  })),
  {
    id: 'reader-toolbar',
    title: '切换正文、思维导图和编辑状态时工具栏按钮不移动',
    async run(page, assert) {
      const lefts = () => {
        const names = ['听要点', '阅读显示设置', '原文参照', 'AI 问答']
        const all = [...document.querySelectorAll('.workspace-topbar .workspace-topbar-btn')]
        const box = [document.querySelector('.workspace-topbar .topbar-mode'), ...names.map(name => all.find(item => item.getAttribute('aria-label') === name && item.getClientRects().length))]
        return JSON.stringify(box.map(item => item ? Math.round(item.getBoundingClientRect().left) : null))
      }
      await page.waitFor('.topbar-mode')
      assert.equal(await page.evaluate(() => document.querySelector('.workspace-topbar')?.textContent.includes('复习库')), false, '工具栏仍有复习库')
      for (const [name, target] of [['打开思维导图', '.topbar-mode [aria-label="思维导图"]'], ['返回正文', '.topbar-mode button:first-of-type'], ['进入编辑', '[aria-label="进入编辑模式"]'], ['完成编辑', '[aria-label="退出编辑模式"]']]) {
        const seen = await page.record(lefts, () => page.click(target), 700)
        assert.equal(seen.length, 1, `${name}：${seen.join(' → ')}`)
        assert.ok(!seen[0].includes('null'), `${name}后缺少按钮：${seen[0]}`)
      }
    },
  },
  {
    id: 'reader-menu',
    title: '工具栏“…”菜单包含生成设置、生成详情、导出和重命名',
    async run(page, assert) {
      const trigger = '.workspace-topbar [aria-label^="笔记操作"]'
      const labels = () => page.evaluate(() => [...document.querySelectorAll('[role=menu] [role=menuitem]')].map(item => item.textContent.trim()))
      await page.click(trigger)
      assert.deepEqual(await labels(), ['生成设置', '生成详情', '导出', '重命名'])
      for (const [index, title] of [[2, '导出'], [3, '重命名']]) {
        if (!(await labels()).length) await page.click(trigger)
        await page.evaluate(i => document.querySelectorAll('[role=menu] [role=menuitem]')[i].click(), index)
        await page.waitFor('[role=dialog]')
        assert.ok(await page.evaluate(text => document.querySelector('[role=dialog]').textContent.includes(text), title), `没有打开${title}窗口`)
        await page.evaluate(() => [...document.querySelectorAll('[role=dialog] button')].find(item => ['取消', '关闭', 'Close'].includes(item.textContent.trim())).click())
        await page.sleep(400)
      }
    },
  },
  {
    id: 'outline-entry',
    title: '目录按钮在正文左上角，面板在原处打开，关闭后焦点回到按钮',
    async run(page, assert) {
      const box = selector => page.evaluate(s => { const r = document.querySelector(s).getBoundingClientRect(); return { left: r.left, top: r.top } }, selector)
      await page.waitFor('.reader-outline-button')
      assert.equal(await page.evaluate(() => Boolean(document.querySelector('.workspace-topbar [aria-label="目录"]'))), false, '工具栏仍有目录按钮')
      const layout = await box('.reader-content-layout')
      const button = await box('.reader-outline-button')
      assert.ok(button.left - layout.left < 20 && button.top - layout.top < 20, `按钮位置 ${JSON.stringify({ layout, button })}`)
      await page.click('.reader-outline-button')
      await page.sleep(600)
      const panel = await box('.reading-outline-shell')
      const moved = await box('.reader-content-layout')
      assert.ok(Math.abs((panel.left - moved.left) - (button.left - layout.left)) < 12 && Math.abs((panel.top - moved.top) - (button.top - layout.top)) < 12, `面板位置 ${JSON.stringify({ panel, moved })}`)
      assert.match(await page.evaluate(() => document.querySelector('.reading-outline-header').textContent), /已读 \d+%/)
      await page.click('[aria-label="收起目录"]')
      await page.sleep(400)
      assert.equal(await page.evaluate(() => document.activeElement?.className), 'reader-outline-button', '焦点没有回到目录按钮')
    },
  },
  {
    id: 'edit-finish',
    title: '点“完成”会保存正在编辑的一段，目录标重仍在',
    async run(page, assert) {
      await page.waitFor('.reading-outline-rail-marker')
      await page.evaluate(() => document.querySelector('.reading-outline-rail-marker').focus())
      await page.waitFor('.reading-outline-bookmark')
      await page.evaluate(() => document.querySelector('.reading-outline-bookmark').click())
      await page.waitFor('.reading-outline-bookmark-dot')
      await page.click('[aria-label="进入编辑模式"]')
      await page.sleep(300)
      await page.evaluate(() => [...document.querySelectorAll('.note-p')].find(item => item.getClientRects().length).click())
      await page.waitFor('.note-section textarea')
      await page.evaluate(() => {
        const input = document.querySelector('.note-section textarea')
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(input, input.value + '补充一句。')
        input.dispatchEvent(new Event('input', { bubbles: true }))
      })
      await page.click('[aria-label="退出编辑模式"]')
      await page.waitFor('[aria-label="进入编辑模式"]')
      await page.sleep(500)
      assert.equal(await page.evaluate(() => [...document.querySelectorAll('.note-p')].some(item => item.textContent.includes('补充一句。'))), true, '修改没有保存')
      assert.equal(await page.evaluate(() => document.querySelectorAll('.reading-outline-bookmark-dot').length), 1, '目录标重消失')
    },
  },
  {
    id: 'warm-theme',
    title: '护眼模式只在设置里提供，选中后主界面配色跟随，可从侧栏切回',
    async run(page, assert) {
      const surface = () => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--surface-page').trim())
      const pressed = () => page.evaluate(() => document.querySelectorAll('.workspace-theme-btn[aria-pressed=true]').length)
      await page.waitFor('.workspace-theme-pill')
      assert.equal(await page.evaluate(() => document.querySelectorAll('.workspace-theme-btn').length), 3, '侧栏不应出现护眼选项')
      await page.evaluate(() => { location.hash = '#/settings/appearance' })
      await page.waitFor('.appearance-mini--warm')
      await page.click('.appearance-modes button[aria-label="护眼"]')
      await page.sleep(300)
      assert.equal(await surface(), '#faf8f1')
      assert.equal(await pressed(), 0, '护眼模式下侧栏三项都不应选中')
      await page.evaluate(() => document.querySelector('.workspace-theme-btn[aria-label="深色模式"]').click())
      await page.sleep(900)
      assert.equal(await page.evaluate(() => document.documentElement.classList.contains('warm')), false, '切到深色后仍有护眼样式')
      assert.equal(await surface(), '#191a1d')
      assert.equal(await pressed(), 1)
    },
  },
  {
    id: 'settings-structure',
    title: '设置共 8 页，听学在“语音”，运行状态并入“关于与状态”，会话上限选中即保存',
    async run(page, assert) {
      const go = async route => { await page.evaluate(hash => { location.hash = hash }, `#/settings/${route}`); await page.waitFor('.settings-page h1'); await page.sleep(500) }
      const text = selector => page.evaluate(s => [...document.querySelectorAll(s)].map(item => item.textContent.trim()), selector)
      await go('general')
      assert.deepEqual(await text('.settings-menu-scroll .settings-menu-item'), ['常规', '模型与 API', '外观', '语音', '视频下载', '连接与集成', '存储与维护', '关于与状态'])
      assert.deepEqual(await text('.settings-page .settings-section-title'), ['工作区', '笔记生成', '对话'])
      const limit = '[data-setting-target="general-organizer-retention"]'
      assert.equal(await page.evaluate(s => document.querySelectorAll(`${s} button, ${s} input`).length, limit), 1, '会话上限应只有一个控件')
      const pick = async label => {
        await page.click(`${limit} button`)
        await page.waitFor('[role=option]')
        await page.evaluate(name => [...document.querySelectorAll('[role=option]')].find(item => item.textContent.trim() === name).setAttribute('data-pick', ''), label)
        await page.click('[data-pick]')
        await page.sleep(700)
      }
      await pick('20 个')
      await go('appearance')
      assert.equal((await text('.settings-page .settings-row h2')).includes('背景'), false)
      await go('general')
      assert.deepEqual(await text(`${limit} button`), ['20 个'], '选中后没有保存')

      // 需要清理旧会话时先确认，取消后回到原来的数量
      await page.evaluate(() => window.bilinotePreview.createSessions(7))
      await pick('5 个')
      await page.waitFor('.organizer-retention-dialog')
      await page.click('.organizer-retention-actions button')
      await page.sleep(400)
      assert.deepEqual(await text(`${limit} button`), ['20 个'], '取消后应回到已保存的数量')

      await go('transcriber')
      assert.deepEqual((await text('.settings-page .settings-section-title')).filter(item => item.startsWith('音频')), ['音频转写', '音频听学'])
      assert.ok((await text('.settings-page .settings-row h2')).includes('语音来源'), '语音页没有听学设置')
      await go('monitor')
      assert.ok(await page.evaluate(() => location.hash.endsWith('/settings/about')), '旧地址应转到“关于与状态”')
      assert.ok((await text('.settings-page .settings-row h2')).includes('FFmpeg'))
    },
  },
  {
    id: 'skeleton-shift',
    title: '骨架屏换成正式内容时位置和高度不变，载入很快时不出现',
    async run(page, assert) {
      const tops = (selector, count) => page.evaluate(s => [...document.querySelectorAll(s)].filter(item => item.getClientRects().length).map(item => {
        const box = item.getBoundingClientRect()
        return [box.left, box.top, box.height]
      }), selector).then(list => list.slice(0, count))
      const same = (before, after, name) => {
        assert.ok(before.length && before.length === after.length, `${name}：${before.length} 与 ${after.length} 项`)
        before.forEach((box, index) => box.forEach((value, axis) => assert.ok(Math.abs(value - after[index][axis]) <= 2, `${name} 第 ${index + 1} 项：${box} → ${after[index]}`)))
      }
      const latency = value => page.evaluate(ms => sessionStorage.setItem('bilinote-preview-latency', String(ms)), value)

      // 笔记库还没读出来时的列表与正文
      await page.waitFor('[data-index]')
      await page.sleep(500)
      const notes = await tops('.workspace-sidebar [data-index]', 5)
      const source = await tops('.workspace-body .video-source-row', 1)
      const heading = await tops('.note-sec-head', 1)
      await page.evaluate(() => window.bilinotePreview.unloadLibrary())
      await page.waitFor('.workspace-sidebar .skeleton-area')
      // 看动画设定而不是当下的透明度，机器慢时也不会误判
      for (const reduced of [false, true]) {
        const appear = await page.evaluate(value => {
          const root = document.documentElement, before = root.dataset.reducedMotion
          if (value) root.dataset.reducedMotion = 'true'
          const effect = document.querySelector('.workspace-sidebar .skeleton-area').getAnimations()[0]?.effect
          const result = effect && { ...effect.getTiming(), from: effect.getKeyframes()[0].opacity }
          if (value) { if (before === undefined) delete root.dataset.reducedMotion; else root.dataset.reducedMotion = before }
          return result
        }, reduced)
        assert.ok(appear && appear.delay >= 100 && appear.fill === 'both' && appear.from === '0', `骨架屏应延迟出现（减少动画：${reduced}）：${JSON.stringify(appear)}`)
      }
      same(await tops('.workspace-sidebar .skeleton-area > div > div', 5), notes, '笔记列表')
      const area = await tops('.workspace-body .video-source-row', 1)
      same(area.map(([left, top]) => [left, top]), source.map(([left, top]) => [left, top]), '来源行')
      same(await tops('.reader-skeleton-heading', 1), heading, '第一节标题')
      await page.evaluate(() => { window.bilinotePreview.reloadLibrary() })
      await page.waitFor('[data-index]')

      await latency(700)
      await page.evaluate(() => document.querySelector('.workspace-rail [aria-label^="今日复习"]').click())
      await page.waitFor('.review-bank-panel .skeleton-area')
      await page.sleep(300)
      const cards = await tops('.review-bank-panel .skeleton-area > div > div', 5)
      await page.waitFor('.review-bank-panel article')
      same(cards, await tops('.review-bank-panel article', 5), '错题库')
      await page.key('Escape')

      for (const [name, count] of [['about', 9], ['storage', 5]]) {
        await page.evaluate(route => { location.hash = `#/settings/${route}` }, name)
        await page.waitFor('.settings-page .skeleton-area')
        const before = (await tops('.settings-page > *', count)).map(([left, top]) => [left, top])
        for (const end = Date.now() + 4000; Date.now() < end && await page.evaluate(() => Boolean(document.querySelector('.settings-page .skeleton-area')));) await page.sleep(100)
        same(before, (await tops('.settings-page > *', count)).map(([left, top]) => [left, top]), `设置 ${name}`)
      }
    },
  },
  {
    id: 'mindmap-view',
    title: '导图打开时文字可读，点圆点节点不移位，切换视图后位置和展开状态不变',
    async run(page, assert) {
      const state = () => page.evaluate(() => {
        const svg = document.querySelector('.mindmap-canvas')
        const box = svg.getBoundingClientRect()
        const nodes = [...svg.querySelectorAll('.markmap-node .mm-text')].map(item => item.getBoundingClientRect())
        return {
          transform: svg.querySelector(':scope > g').getAttribute('transform'),
          count: nodes.length,
          scale: Number(svg.querySelector(':scope > g').getAttribute('transform').match(/scale\(([\d.]+)/)[1]),
          outside: nodes.filter(r => r.left < box.left || r.right > box.right || r.top < box.top || r.bottom > box.bottom).length,
        }
      })
      await openMindmap(page)
      const opened = await state()
      assert.ok(opened.scale >= 0.8 && opened.scale <= 1, `打开时的缩放：${opened.scale}`)
      assert.ok(opened.count >= 9 && opened.outside === 0, `打开时有 ${opened.outside} 个节点在画面外`)
      assert.equal(await page.evaluate(() => performance.getEntriesByType('resource').filter(item => /^https?:/.test(item.name) && new URL(item.name).origin !== location.origin).length), 0, '导图不应从网上加载资源')

      for (const name of ['压测验收与', '数据库连接池']) {
        const before = await mindmapNode(page, name)
        const text = () => mindmapNode(page, name, '.mm-text')
        const place = await text()
        const count = (await state()).count
        await page.clickAt(...before)
        await page.sleep(500)
        const after = await text()
        assert.ok((await state()).count > count, `${name} 没有展开`)
        assert.ok(Math.abs(after[1] - place[1]) <= 2, `${name} 展开后上下移动了 ${after[1] - place[1]}px`)
      }
      const kept = await state()
      await page.click(textButton)
      await page.waitFor('.structured-note-shell')
      await openMindmap(page)
      const back = await state()
      assert.deepEqual([back.transform, back.count], [kept.transform, kept.count], '切回导图后位置或展开状态变了')

      await page.click('.mindmap-actions [aria-label="全部展开"]')
      await page.sleep(500)
      const all = await state()
      assert.ok(all.count > kept.count && all.scale >= 0.8, `全部展开后的缩放：${all.scale}`)
      await page.click('.mindmap-actions [aria-label="看全图"]')
      await page.sleep(500)
      assert.equal((await state()).outside, 0, '看全图时仍有节点在画面外')
      await page.click('.mindmap-actions [aria-label="收起到章节"]')
      await page.sleep(500)
      assert.equal((await state()).count, 9)
    },
  },
  {
    id: 'mindmap-jump',
    title: '点导图文字回到正文对应位置，旧版笔记也能定位，正文位置不丢',
    async run(page, assert) {
      const top = () => page.evaluate(() => Math.round(document.querySelector('[data-testid="reader-viewport"]').scrollTop))
      const open = async (name, highlight) => {
        await page.clickAt(...await mindmapNode(page, name, '.mm-text'))
        await page.waitFor(highlight)
        await page.sleep(300)
        return page.evaluate(selector => {
          const item = document.querySelector(selector)
          const box = document.querySelector('[data-testid="reader-viewport"]').getBoundingClientRect()
          const r = item.getBoundingClientRect()
          return { text: item.textContent.trim(), seen: r.top >= box.top - 2 && r.top < box.bottom - 40 }
        }, highlight)
      }
      await openMindmap(page)
      const section = await open('事务隔离级别', '.anchor-pulse-highlight')
      assert.ok(section.seen && section.text.startsWith('事务隔离级别'), JSON.stringify(section))
      const position = await top()
      assert.ok(position > 300)
      await openMindmap(page)
      await page.click(textButton)
      await page.waitFor('.structured-note-shell')
      await page.sleep(700)
      assert.ok(Math.abs(await top() - position) <= 4, `看完导图回到正文：${position} → ${await top()}`)
      await openMindmap(page)
      await page.clickAt(...await mindmapNode(page, '压测验收与'))
      await page.sleep(500)
      const block = await open('发布前压测验收核对', '.anchor-pulse-highlight')
      assert.ok(block.seen && block.text.startsWith('发布前压测验收核对'), JSON.stringify(block))

      await page.click('[data-note-select]:not([aria-current=true])')
      await page.sleep(900)
      if (!await page.evaluate(() => Boolean(document.querySelector('.mindmap-canvas')))) await openMindmap(page)
      await page.sleep(600)
      const legacy = await open('检查清单', '.reading-block--flash')
      assert.ok(legacy.seen && legacy.text.includes('检查清单'), JSON.stringify(legacy))
    },
  },
  {
    id: 'mindmap-export',
    title: '导图各格式都能导出，内容完整且不引用外部资源',
    async run(page, assert) {
      await openMindmap(page)
      await page.evaluate(() => {
        const create = URL.createObjectURL
        window.exported = []
        URL.createObjectURL = blob => { const url = create.call(URL, blob); window.exported.push(blob); return url }
        HTMLAnchorElement.prototype.click = function () { window.exportedName = this.download }
      })
      const run = async (label, format) => {
        await page.evaluate(() => { window.exported = []; window.exportedName = '' })
        await page.click('[aria-label="导出思维导图"]')
        await page.waitFor('.mindmap-export-menu')
        await page.evaluate(name => [...document.querySelectorAll('.mindmap-export-menu button')].find(item => item.textContent.trim() === name).setAttribute('data-pick', ''), label)
        await page.click('.mindmap-export-menu [data-pick]')
        for (const end = Date.now() + 15000; Date.now() < end && !await page.evaluate(() => window.exportedName);) await page.sleep(100)
        assert.ok((await page.evaluate(() => window.exportedName)).endsWith(`.${format}`), `${label} 没有导出`)
        return page.evaluate(async binary => {
          const blob = window.exported.at(-1)
          if (!binary) return blob.text()
          const image = await createImageBitmap(blob)
          return [image.width, image.height]
        }, format === 'png')
      }
      const svg = await run('SVG 矢量图', 'svg')
      const nodes = svg.match(/class="[^"]*markmap-node/g)?.length || 0
      assert.ok(nodes > 60, `SVG 只有 ${nodes} 个节点`)
      assert.ok(!/<foreignObject|var\(--/.test(svg), 'SVG 应能在其他软件里打开')
      const [width, height] = await run('PNG 图片', 'png')
      assert.ok(width > 1500 && height > 1500, `PNG 尺寸 ${width}×${height}`)
      const html = await run('离线网页', 'html')
      assert.ok(html.includes('压测验收与容量规划清单') && !/<(?:script|link)[^>]+(?:src|href)=/.test(html))
      assert.ok((await run('XMind', 'xmind')).startsWith('PK'))
      assert.equal(await page.evaluate(() => document.querySelectorAll('svg.markmap').length), 1, '导出后留下了多余的画布')
    },
  },
  {
    id: 'caption-translation',
    title: '字幕翻译显示进度，可停止和继续，阅读位置不跳，长字幕说明没有自动翻译的原因',
    async run(page, assert) {
      const bar = () => page.evaluate(() => document.querySelector('.caption-bar')?.textContent ?? null)
      const press = async label => {
        await page.evaluate(name => {
          document.querySelectorAll('[data-pick]').forEach(item => item.removeAttribute('data-pick'))
          ;[...document.querySelectorAll('.caption-bar button')].find(item => item.textContent === name).setAttribute('data-pick', '')
        }, label)
        await page.click('.caption-bar [data-pick]')
        await page.sleep(300)
      }
      const until = async (test, message) => {
        for (const end = Date.now() + 15000; Date.now() < end; await page.sleep(100)) if (test(await bar() || '')) return
        throw new Error(`${message}：${await bar()}`)
      }
      const row = start => page.evaluate(value => {
        const item = document.querySelector(`.transcript-viewer [data-transcript-start="${value}"]`)
        return item && { text: item.textContent, top: Math.round(item.getBoundingClientRect().top) }
      }, start)

      await page.click('.workspace-topbar-btn[aria-label="原文参照"]')
      await page.waitFor('.transcript-viewer')
      await page.sleep(300)
      assert.equal(await bar(), null, '中文字幕不需要翻译栏')

      await page.evaluate(() => window.bilinotePreview.foreignCaptions(300, '字幕有 300 句，较长，没有自动翻译'))
      await page.waitFor('.caption-bar')
      assert.equal(await bar(), '字幕有 300 句，较长，没有自动翻译译成简体中文')
      await press('译成简体中文')
      await until(text => /正在翻译 \d+\/300/.test(text), '没有显示进度')
      await until(text => /正在翻译 [1-9]\d*\/300/.test(text), '进度没有前进')
      assert.ok((await row(0)).text.includes('欢迎回来') && (await row(0)).text.includes('Welcome back'), '默认应显示双语')
      await press('停止')
      const stopped = await bar()
      assert.match(stopped, /已停止 · 已译 \d+\/300继续翻译$/)
      await page.sleep(2500)
      assert.equal(await bar(), stopped, '停止后仍在翻译')

      // 滚到还没译的位置，译文补上来时正在看的那一句留在原处
      await press('继续翻译')
      await page.evaluate(() => { document.querySelector('.transcript-viewer .overflow-y-auto').scrollTop = 9000 })
      await page.sleep(300)
      const start = await page.evaluate(() => {
        const list = document.querySelector('.transcript-viewer .overflow-y-auto')
        const top = list.getBoundingClientRect().top
        const item = [...document.querySelectorAll('.transcript-viewer [data-transcript-start]')].find(row => row.getBoundingClientRect().top >= top + 60)
        list.scrollTop += item.getBoundingClientRect().top - top - 8
        return item.dataset.transcriptStart
      })
      await page.sleep(200)
      const before = await row(start)
      await until(text => text.endsWith('重译'), '没有译完')
      const after = await row(start)
      assert.ok(after && Math.abs(after.top - before.top) <= 4, `正在看的字幕从 ${before.top} 移到 ${after?.top}`)

      await page.evaluate(() => { document.querySelector('.transcript-viewer .overflow-y-auto').scrollTop = 0 })
      await press('译文')
      assert.ok(!(await row(0)).text.includes('Welcome back'), '“译文”仍显示原文')
      await press('原文')
      assert.ok(!(await row(0)).text.includes('欢迎回来'), '“原文”仍显示译文')
      await press('重译')
      assert.ok((await bar()).includes('重译全部 300 句？会再次产生模型费用。'), '重译前没有确认')
      await press('取消')
      assert.ok((await bar()).endsWith('重译'))

      await page.evaluate(() => { location.hash = '#/settings/general' })
      await page.waitFor('[data-setting-target="general-caption-auto"] button')
      await page.sleep(400)
      assert.deepEqual(await page.evaluate(() => ['auto', 'language'].map(name => document.querySelector(`[data-setting-target="general-caption-${name}"] button`).textContent.trim())), ['260 句以内（默认）', '简体中文'])
    },
  },
  {
    id: 'tutorial-steps',
    title: '教程步骤版：勾选、精简、改步骤、换图和补写',
    query: '?tutorial=1',
    async run(page, assert) {
      const text = selector => page.evaluate(s => document.querySelector(s)?.textContent.trim() ?? null, selector)
      const press = async (scope, name) => {
        const point = await page.evaluate((s, label) => {
          const button = [...document.querySelectorAll(`${s} button`)].find(item => item.textContent.trim() === label && !item.disabled)
          button?.scrollIntoView({ block: 'nearest' })
          const r = button?.getBoundingClientRect()
          return r && [r.left + r.width / 2, r.top + r.height / 2]
        }, scope, name)
        assert.ok(point, `没有“${name}”按钮`)
        await page.clickAt(...point)
      }
      const progress = () => text('.tutorial-bar > span')
      await openNote(page, '教程步骤版')
      await page.waitFor('.note-step')
      assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll('.note-step-num')].map(item => item.textContent)), ['1', '2', '3', '4', '5', '6', '7', '8', '7'], '两种方案应从同一个数开始')
      await page.click('.note-step-num')
      assert.equal(await progress(), '已做 1 / 8')

      await press('.tutorial-bar', '精简')
      await page.sleep(200)
      const shown = () => page.evaluate(() => ['.note-step-shot', '.is-expect', '.is-fallback', '.is-caution', '.is-check', '.note-step-params'].map(s => Boolean(document.querySelector(`.note-step ${s}`).getClientRects().length)))
      assert.deepEqual(await shown(), [false, false, false, true, true, true], '精简应只留操作、参数、注意和待核对')
      await press('.tutorial-bar', '详细')

      // 编辑：点空白处不丢内容，保存后勾选还在
      await page.click('[aria-label="进入编辑模式"]')
      await page.click('.note-step .is-expect')
      await page.waitFor('.fields-editor textarea:focus')
      await page.type('并回车')
      await page.click('.fields-editor-row:nth-child(4) > span')
      await page.sleep(200)
      assert.ok(await text('.fields-editor'), '点编辑框里的空白处不应退出')
      const choices = await page.evaluate(() => [...document.querySelectorAll('.step-shot-choices button')].map(item => [item.textContent, item.getAttribute('aria-pressed')]))
      assert.deepEqual(choices, [['不配图', 'false'], ['01:36', 'true'], ['01:22', 'false']])
      await press('.step-shot-choices', '01:22')
      await press('.fields-editor-actions', '保存')
      for (let i = 0; i < 40 && await text('.fields-editor'); i += 1) await page.sleep(50)
      const third = await page.evaluate(() => { const item = document.querySelectorAll('.note-step')[2]; return [item.querySelector('.note-step-action').textContent, item.querySelector('img').alt] })
      assert.deepEqual(third, ['在左下角“添加柱体”面板填参数并回车01:20', '视频截图 01:22'])
      assert.equal(await progress(), '已做 1 / 8', '编辑后勾选进度丢失')
      await page.click('[aria-label="退出编辑模式"]')
      await page.waitFor('[aria-label="进入编辑模式"]')

      // 补写：先确认费用，取消时不请求
      await press('.tutorial-gap', '补上这一段')
      await page.waitFor('[role="alertdialog"]')
      assert.match(await text('[role="alertdialog"]'), /补上 04:02–04:22？向 .+ 发送一次请求，会产生模型费用。/)
      await press('[role="alertdialog"]', '取消')
      await page.sleep(400)
      assert.equal(await text('.tutorial-gap-action'), '补上这一段')
      await press('.tutorial-gap', '补上这一段')
      await page.waitFor('[role="alertdialog"]')
      await press('[role="alertdialog"]', '补上')
      for (let i = 0; i < 60 && await text('.tutorial-gap'); i += 1) await page.sleep(50)
      assert.equal(await text('.tutorial-gap'), null, '补完后提示仍在')
      assert.equal(await progress(), '已做 1 / 9', '补写后步数或勾选不对')
    },
  },
  {
    id: 'tutorial-convert',
    title: '旧教程笔记原样显示，确认费用后才换成步骤版',
    query: '?tutorial=1',
    async run(page, assert) {
      const exists = selector => page.evaluate(s => Boolean(document.querySelector(s)), selector)
      const menu = async () => {
        await page.click('.workspace-topbar-toolbar [aria-haspopup="menu"]')
        await page.waitFor('[role="menu"]')
        return page.evaluate(() => {
          const item = [...document.querySelectorAll('[role="menu"] button')].find(button => button.textContent.includes('步骤版'))
          const r = item?.getBoundingClientRect()
          return r ? [r.left + r.width / 2, r.top + r.height / 2] : null
        })
      }
      await openNote(page, '旧教程笔记')
      await page.waitFor('.structured-note-shell .note-list')
      assert.ok(!await exists('.note-step') && !await exists('.tutorial-bar'), '旧笔记的显示不应改变')
      const point = await menu()
      assert.ok(point, '菜单里没有“换成步骤版”')
      await page.clickAt(...point)
      await page.waitFor('[role="alertdialog"]')
      assert.match(await page.evaluate(() => document.querySelector('[role="alertdialog"]').textContent), /换成步骤版？用 .+重新生成，会产生模型费用/)
      await page.click('[role="alertdialog"] [data-slot="dialog-footer"] button:last-child')
      await page.waitFor('.note-step')
      assert.equal(await menu(), null, '已经是步骤版，不应再出现这一项')
    },
  },
]
