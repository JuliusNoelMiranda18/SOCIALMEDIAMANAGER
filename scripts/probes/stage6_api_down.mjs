// Stage 6 / ISSUE-011 reproduction B, live: stop the api, the dashboard must show
// "Cannot reach the server", then start the api and the page must recover by itself.
// Run from the repo root with the stack up:  node scripts/probes/stage6_api_down.mjs
// (uses Playwright from web/node_modules; restarts the api container even on failure)
import { execSync } from 'node:child_process'
import { createRequire } from 'node:module'

const require = createRequire(new URL('../../web/package.json', import.meta.url))
const { chromium } = require('playwright')
const BASE = process.env.WEB_URL ?? 'http://localhost:5173'
const sh = (c) => execSync(c, { stdio: 'pipe' }).toString().trim()
const t0 = Date.now()
const log = (m) => console.log(`[${((Date.now() - t0) / 1000).toFixed(1)}s] ${m}`)

let ok = false
// Bundled Playwright browser if installed, else the system Chrome (PW_CHANNEL=chrome).
const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {})
try {
  sh('docker compose stop api')
  log('api stopped')
  const code = sh(`curl -s -o /dev/null -w '%{http_code}' ${BASE}/api/posts`)
  log(`proxy GET /api/posts -> ${code}`)
  if (!['502', '503', '504'].includes(code)) throw new Error(`expected 502/503/504, got ${code}`)

  const page = await browser.newPage()
  await page.goto(`${BASE}/#/`)
  await page.getByText(/Cannot reach the server/).waitFor({ timeout: 15000 })
  log('page shows "Cannot reach the server"')

  sh('docker compose start api')
  log('api started; waiting for the page to recover without a reload')
  await page.getByText(/Cannot reach the server/).waitFor({ state: 'detached', timeout: 90000 })
  log('error banner gone (recovered)')
  ok = true
} finally {
  await browser.close()
  try { sh('docker compose start api') } catch {}
}
console.log(ok ? 'PASS' : 'FAIL')
process.exit(ok ? 0 : 1)
