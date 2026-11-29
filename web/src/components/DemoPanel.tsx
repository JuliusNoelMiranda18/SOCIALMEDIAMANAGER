import { useState } from 'react'
import { api } from '../api'
import { usePolled } from '../hooks'

const RATE_LIMIT_ON = { enabled: true, count: 2, retry_after_seconds: 2 }

/** Dev-only switches on the fake platform and the API test clock. Never part of the real product. */
export function DemoPanel() {
  // rate_limit auto-switches off after `count` 429s, so keep re-reading while it is on
  const control = usePolled(api.getControl, (c) => c.rate_limit.enabled)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string }>()

  const run = async <T,>(fn: () => Promise<T>, ok: (r: T) => string) => {
    setBusy(true)
    try {
      const r = await fn()
      setMsg({ ok: true, text: ok(r) })
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy(false)
      control.reload()
    }
  }
  const c = control.data
  const rl = !!c?.rate_limit.enabled
  const forged = !!c?.forged_signature

  return (
    <aside className="demo" aria-labelledby="demo-h">
      <h2 id="demo-h" className="demo__h">
        <span className="demo__tag">Dev only</span> Demo controls
      </h2>
      <p className="demo__sub">Drives the fake platform and the test clock. Not part of the product.</p>
      {control.error && !c && <p className="flash flash--error" role="alert">Fake platform unreachable: {control.error}</p>}

      <div className="demo__group">
        <h3>Fake platform</h3>
        <Toggle
          label="Rate limit (429)"
          detail="Next 2 posts get 429, Retry-After 2 s"
          on={rl}
          disabled={busy || !c}
          onClick={() => run(() => api.setControl({ rate_limit: rl ? { enabled: false } : RATE_LIMIT_ON }), () => (rl ? 'Rate limit off.' : 'Rate limit on: the next 2 posts get 429.'))}
        />
        <Toggle
          label="Forged webhook signature"
          detail="Delivery callbacks fail verification"
          on={forged}
          disabled={busy || !c}
          onClick={() => run(() => api.setControl({ forged_signature: !forged }), () => (forged ? 'Webhooks signed correctly again.' : 'Webhooks now carry a forged signature.'))}
        />
        <button type="button" className="btn btn--ghost btn--block" disabled={busy} onClick={() => run(api.resetFake, () => 'Fake platform reset.')}>
          Reset fake platform
        </button>
      </div>

      <div className="demo__group">
        <h3>Test clock</h3>
        <div className="demo__row">
          {[
            { s: 60, label: '+60 s' },
            { s: 300, label: '+5 min' },
          ].map(({ s, label }) => (
            <button
              key={s}
              type="button"
              className="btn"
              disabled={busy}
              aria-label={`Advance time ${label}`}
              onClick={() => run(() => api.advanceTime(s), (r) => `Advanced ${label}: ${r.shifted} job(s) moved earlier.`)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <p className={`flash ${msg ? (msg.ok ? 'flash--ok' : 'flash--error') : ''}`} role="status" aria-live="polite">
        {msg?.text}
      </p>
    </aside>
  )
}

function Toggle({ label, detail, on, disabled, onClick }: { label: string; detail: string; on: boolean; disabled: boolean; onClick: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} className={`toggle ${on ? 'toggle--on' : ''}`} disabled={disabled} onClick={onClick}>
      <span className="toggle__text">
        <span className="toggle__label">{label}</span>
        <span className="toggle__detail">{detail}</span>
      </span>
      <span className="toggle__state">
        <span className="toggle__track" aria-hidden="true">
          <span className="toggle__thumb" />
        </span>
        {on ? 'On' : 'Off'}
      </span>
    </button>
  )
}
