import { expect, test, type Page } from '@playwright/test'

// The whole Stage 6 demo flow (handoff steps 1-7), through the UI only.
test('demo flow: create, preview, schedule, rate limit, forged webhook, history', async ({ page, request }) => {
  const problems: string[] = []
  page.on('console', (m) => m.type() === 'error' && problems.push(`console.error: ${m.text()}`))
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`))

  expect((await request.post('/fake/_control/reset')).ok()).toBeTruthy()
  const entry = (platform: string) => page.locator(`article.entry[data-platform="${platform}"]`)
  const demo = page.getByRole('complementary', { name: /demo controls/i })

  // 1. Create
  const title = `Smoke launch ${Date.now()}`
  await page.goto('/#/new')
  await page.getByRole('button', { name: 'Create campaign' }).click()
  await expect(page.getByText('Give the post a title.')).toBeVisible() // client-side validation
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Body').fill('We launched a new product today. It is fast and cheap! Come and see.')
  await page.getByLabel(/Brand/).fill('Acme')
  await page.getByRole('button', { name: 'Create campaign' }).click()
  await expect(page).toHaveURL(/#\/campaigns\/\d+$/)

  // 2. Preview: image (loaded, exact size shown) + caption per platform
  for (const p of ['instagram', 'x']) {
    await expect(entry(p).locator('figcaption')).toHaveText(/^\d+×\d+$/)
    await expect(entry(p).locator('.caption')).not.toBeEmpty()
    await expect(entry(p).locator('img')).toHaveJSProperty('complete', true)
    expect(await entry(p).locator('img').evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0)
    await expect(entry(p).locator('[data-status]')).toHaveText(/draft/)
  }
  await expect(entry('instagram').locator('figcaption')).toHaveText('1080×1080')

  // 3. Schedule 1 minute out (the default) → job pending, entries queued
  await page.getByRole('button', { name: 'Schedule' }).click()
  await expect(page.locator('[data-job-status]')).toHaveText(/pending/)
  for (const p of ['instagram', 'x']) await expect(entry(p).locator('[data-status]')).toHaveText(/queued/)
  await expect(page.getByText('Live · updating every 2 s')).toBeVisible()

  // 4. Advance time +60 s → published, live (no reload)
  await demo.getByRole('button', { name: 'Advance time +60 s' }).click()
  await expect(demo.getByText(/Advanced \+60 s: \d+ job/)).toBeVisible()
  await expectAll(page, ['instagram', 'x'], 'published')
  await expect(page.locator('[data-job-status]')).toHaveText(/done/)
  await expect(page.getByText('Up to date')).toBeVisible()
  const postHistory = page.getByRole('link', { name: /history/ })
  const historyHref = (await postHistory.getAttribute('href'))!

  // 5. Rate limit on → a second campaign publishes after 429 retries
  await demo.getByRole('switch', { name: /Rate limit/ }).click()
  await expect(demo.getByRole('switch', { name: /Rate limit/ })).toHaveAttribute('aria-checked', 'true')
  await newCampaignFromHistory(page, historyHref)
  await page.getByRole('button', { name: 'Publish now' }).click()
  await expectAll(page, ['instagram', 'x'], 'published')
  const attempts = await page.locator('article.entry [data-attempts]').evaluateAll((dds) => dds.map((d) => Number(d.getAttribute('data-attempts'))))
  expect(Math.max(...attempts)).toBeGreaterThanOrEqual(2) // 429s made attempts climb
  await expect(demo.getByRole('switch', { name: /Rate limit/ })).toHaveAttribute('aria-checked', 'false') // auto-off after 2

  // 6. Forged webhook on → third campaign stays publishing, awaiting verified delivery
  await demo.getByRole('switch', { name: /Forged webhook/ }).click()
  await expect(demo.getByRole('switch', { name: /Forged webhook/ })).toHaveAttribute('aria-checked', 'true')
  await newCampaignFromHistory(page, historyHref)
  await page.getByRole('button', { name: 'Publish now' }).click()
  for (const p of ['instagram', 'x']) {
    await expect(entry(p).getByText('Awaiting verified delivery')).toBeVisible()
    await expect(entry(p).locator('[data-status]')).toHaveText(/publishing/)
  }
  await page.waitForTimeout(3000) // the (rejected) callbacks have landed; nothing moves
  for (const p of ['instagram', 'x']) await expect(entry(p).locator('[data-status]')).toHaveText(/publishing/)
  await demo.getByRole('switch', { name: /Forged webhook/ }).click()
  await expect(demo.getByRole('switch', { name: /Forged webhook/ })).toHaveAttribute('aria-checked', 'false')

  // 7. History: all three campaigns with per-platform status, attempts and job state
  await page.goto(`/${historyHref}`)
  await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible()
  const cards = page.locator('article.history')
  await expect(cards).toHaveCount(3)
  await expect(cards.nth(0).locator('[data-status]')).toHaveText([/publishing/, /publishing/])
  await expect(cards.nth(1).locator('[data-status]')).toHaveText([/published/, /published/])
  await expect(cards.nth(2).locator('[data-status]')).toHaveText([/published/, /published/])
  await expect(cards.nth(2).locator('[data-job-status]')).toHaveText(/done/)

  expect(problems).toEqual([])
})

async function expectAll(page: Page, platforms: string[], status: string) {
  for (const p of platforms)
    await expect(page.locator(`article.entry[data-platform="${p}"] [data-status]`)).toHaveText(new RegExp(status), { timeout: 45_000 })
}

async function newCampaignFromHistory(page: Page, historyHref: string) {
  await page.goto(`/${historyHref}`)
  await page.getByText('New campaign from this post').click()
  await page.getByRole('button', { name: 'Create campaign' }).click()
  await expect(page).toHaveURL(/#\/campaigns\/\d+$/)
}
