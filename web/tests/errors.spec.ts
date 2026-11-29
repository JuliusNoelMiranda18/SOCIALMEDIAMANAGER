import { expect, test, type Page } from '@playwright/test'

// ISSUE-011: 4xx is not retried; gateway errors show the "Cannot reach the server" message.

/** Collect console errors and page errors, ignoring the intended failures for `expectedUrl`. */
function watchProblems(page: Page, expectedUrl: string) {
  const problems: string[] = []
  page.on('console', (m) => {
    if (m.type() !== 'error') return
    if (m.location().url.includes(expectedUrl) || m.text().includes(expectedUrl)) return
    problems.push(`console.error: ${m.text()}`)
  })
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`))
  return problems
}

test('missing campaign: one request, not-found message, no refetch', async ({ page }) => {
  const url = '/api/campaigns/99999999'
  const problems = watchProblems(page, url)
  let hits = 0
  page.on('request', (r) => new URL(r.url()).pathname === url && hits++)

  await page.goto('/#/campaigns/99999999')
  await expect(page.getByRole('alert')).toContainText(/not found/i)
  await page.waitForTimeout(6000)
  expect(hits).toBe(1)
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible()
  expect(problems).toEqual([])
})

test('api returning 502 shows "Cannot reach the server"', async ({ page }) => {
  const problems = watchProblems(page, '/api/posts')
  await page.route('**/api/posts**', (r) => r.fulfill({ status: 502, body: '' }))

  await page.goto('/#/')
  await expect(page.getByText(/Cannot reach the server/)).toBeVisible()
  expect(problems).toEqual([])
})
