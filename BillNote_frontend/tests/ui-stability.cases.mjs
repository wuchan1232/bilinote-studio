// 由 scripts/check-ui-stability.mjs 运行。page 的方法见该脚本的 openPage。
const spread = values => Math.max(...values) - Math.min(...values)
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
      assert.equal(await page.evaluate(() => document.activeElement?.tagName), 'TEXTAREA', '输入框应获得焦点')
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
    title: '切换笔记时复习数和工具栏不闪动',
    async run(page, assert) {
      await page.waitFor('.topbar-review-count')
      // 逐次提交检查，一帧以内的消失也能发现
      await page.evaluate(() => {
        window.__missing = 0
        new MutationObserver(() => { if (document.querySelector('.workspace-topbar-btn') && !document.querySelector('.topbar-review-count')) window.__missing += 1 })
          .observe(document.body, { childList: true, subtree: true })
      })
      const lefts = await page.record(
        () => [...document.querySelectorAll('.workspace-topbar-btn')].find(item => item.textContent.includes('原文参照'))?.getBoundingClientRect().left ?? null,
        () => page.click('[data-note-select][aria-current]:not([aria-current=true]), [data-note-select]:not([aria-current])'))
      assert.equal(await page.evaluate(() => window.__missing), 0, '复习数曾经消失')
      assert.ok(!lefts.includes(null) && spread(lefts) <= 1, `工具栏按钮位置 ${lefts}`)
    },
  },
]
