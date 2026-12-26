// 由 scripts/check-ui-stability.mjs 运行。page 的方法见该脚本的 openPage。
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
]
