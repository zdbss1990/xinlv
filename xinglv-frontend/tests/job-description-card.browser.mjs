import { signInTestAccount } from './account-browser-fixture.mjs'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE
  ? pathToFileURL(process.env.PLAYWRIGHT_MODULE).href : 'playwright-core')
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH })
try {
  const fixture = await browser.newPage()
  await fixture.setContent('<h1>React 项目</h1><p>React 项目基线。</p>')
  const pdf = await fixture.pdf()
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  page.setDefaultTimeout(12_000)
  await page.goto(process.env.XINGLV_TEST_URL ?? 'http://127.0.0.1:5173/')
  await signInTestAccount(page)
  await page.getByRole('button', { name: '新建对话' }).click()
  const mainInput = page.getByRole('textbox', { name: '输入求职需求' })
  const send = page.getByRole('button', { name: '发送', exact: true })
  const cards = page.getByRole('region', { name: '补充岗位描述' })
  const suggestions = page.getByRole('button', { name: '对比并替换' })
  await mainInput.fill('这句话通顺吗？')
  await send.click()
  await page.getByText('普通问答测试回复。', { exact: true }).waitFor()
  assert.equal(await cards.count(), 0)

  await page.locator('input[accept=".pdf,.docx,.txt,.md"]').setInputFiles({
    name: 'JD 卡片测试.pdf', buffer: pdf, mimeType: 'application/pdf',
  })
  const moduleButton = page.getByRole('button', { name: '选择模块：待确认范围' }).first()
  const submitRewrite = async ({ targeted = false, text = '' } = {}) => {
    await moduleButton.click()
    await page.getByRole('checkbox', { name: '确认高亮范围是要改写的模块' }).check()
    await page.getByRole('checkbox', { name: '更简洁', exact: true }).click()
    if (targeted) await page.getByRole('checkbox', { name: '贴合目标岗位', exact: true }).click()
    await page.getByRole('button', { name: '引入对话' }).click()
    if (text) await mainInput.fill(text)
    const accepted = page.waitForResponse(response => response.request().method() === 'POST'
      && /\/api\/rewrite\/.+\/runs$/.test(response.url()))
    await send.click()
    const response = await accepted
    assert.equal(response.status(), 202)
    return (await response.json()).run_id
  }
  await submitRewrite()
  await suggestions.first().waitFor()
  await submitRewrite({ targeted: true, text: '请结合 JD 精简\n岗位描述：React engineer' })
  await suggestions.nth(1).waitFor()
  assert.equal(await cards.count(), 0)

  const supplyRun = await submitRewrite({ targeted: true, text: '针对目标岗位改写这段' })
  await cards.getByText('等待补充', { exact: true }).waitFor()
  assert.equal(await cards.count(), 1)
  assert.equal(await cards.evaluate(card =>
    card.closest('.message-assistant').previousElementSibling.getAttribute('aria-label')), '用户消息')
  assert.equal(await cards.getByRole('button', { name: '补充并继续' }).isEnabled(), false)
  assert.equal(await mainInput.isVisible(), true)
  await page.getByRole('button', { name: '新建对话' }).click()
  await cards.waitFor({ state: 'hidden' })
  await page.getByRole('button', { name: '这句话通顺吗？', exact: true }).click()
  await cards.getByText('等待补充', { exact: true }).waitFor()
  await page.reload()
  await cards.getByRole('textbox', { name: '岗位 JD' }).fill('岗位职责和要求：React engineer')
  const supplied = page.waitForResponse(response => response.url().endsWith(`/runs/${supplyRun}/commands`))
  await cards.getByRole('button', { name: '补充并继续' }).click()
  assert.equal((await (await supplied).json()).run_id, supplyRun)
  if (process.env.REWRITE_MODEL_DELAY_MS) await cards.getByText('已补充 · 处理中', { exact: true }).waitFor()
  await suggestions.nth(2).waitFor()
  await cards.getByText('已补充', { exact: true }).waitFor()
  assert.equal(await cards.count(), 1)

  const generalRun = await submitRewrite({ targeted: true })
  const generalCard = cards.nth(1)
  await generalCard.getByText('等待补充', { exact: true }).waitFor()
  const resumed = page.waitForResponse(response => response.url().endsWith(`/runs/${generalRun}/commands`))
  await generalCard.getByRole('button', { name: '改为通用优化' }).click()
  assert.equal((await (await resumed).json()).effective_mode, 'general')
  await suggestions.nth(3).waitFor()
  await generalCard.getByText('已改为通用优化', { exact: true }).waitFor()

  await submitRewrite({ targeted: true })
  const cancelled = cards.nth(2)
  await cancelled.getByText('等待补充', { exact: true }).waitFor()
  await cancelled.getByRole('button', { name: '取消', exact: true }).click()
  await cancelled.getByText('已取消', { exact: true }).waitFor()
  assert.equal(await cancelled.getByRole('textbox').count(), 0)
  assert.equal(await suggestions.count(), 4)
  await page.reload()
  await cards.nth(2).getByText('已取消', { exact: true }).waitFor()
  console.log('PASS: direct replies, inline JD, inline wait, reload, supply, general, cancel, same run and one reply')
} finally {
  await browser.close()
}
