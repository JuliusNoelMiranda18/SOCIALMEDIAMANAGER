import { useState, type FormEvent } from 'react'
import { api, fmtTime, isActive, mediaUrl, type CampaignOut, type EntryOut } from '../api'
import { ErrorState, JobBadge, Loading, PLATFORM_LABEL, StatusBadge } from '../components/ui'
import { usePolled } from '../hooks'

// <input type="datetime-local" step="1"> wants local "YYYY-MM-DDTHH:MM:SS"
function localInputValue(d: Date) {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}
// Exactly 1 minute out, so "Advance +60 s" in the demo panel makes it due.
const inAMinute = () => localInputValue(new Date(Date.now() + 60_000))

export function CampaignDetail({ id }: { id: number }) {
  const campaign = usePolled(() => api.getCampaign(id), isActive)
  if (campaign.loading && !campaign.data) return <Loading what="campaign" />
  if (!campaign.data) return <ErrorState message={campaign.error ?? 'Not found.'} onRetry={campaign.reload} />
  return <Detail c={campaign.data} live={isActive(campaign.data)} stale={campaign.error} reload={campaign.reload} />
}

function Detail({ c, live, stale, reload }: { c: CampaignOut; live: boolean; stale?: string; reload: () => void }) {
  const job = c.jobs[0]
  return (
    <section aria-labelledby="campaign-h">
      <div className="page-head">
        <div>
          <nav aria-label="Breadcrumb" className="crumbs">
            <a href="#/">Posts</a>
            <span aria-hidden="true">/</span>
            <a href={`#/posts/${c.post_id}`}>Post #{c.post_id} history</a>
          </nav>
          <h1 id="campaign-h">Campaign #{c.id}</h1>
          <p className="muted">
            {c.brand_name ? <>Brand {c.brand_name} · </> : null}Created {fmtTime(c.created_at)}
          </p>
        </div>
        <LiveDot live={live} />
      </div>
      {stale && (
        <p className="banner banner--error" role="alert">
          Lost contact with the API ({stale}). Showing the last known state, retrying…
        </p>
      )}

      <div className="card controls">
        <PublishControls c={c} onDone={reload} />
        <div className="job" aria-live="polite">
          <h2 className="h-sm">Latest job</h2>
          {job ? (
            <dl className="kv">
              <dt>Status</dt>
              <dd><JobBadge status={job.status} /></dd>
              <dt>Run at</dt>
              <dd className="mono">{fmtTime(job.run_at)}</dd>
              <dt>Attempts</dt>
              <dd className="mono">{job.attempts}</dd>
              {job.last_error && (
                <>
                  <dt>Last error</dt>
                  <dd className="error-text">{job.last_error}</dd>
                </>
              )}
            </dl>
          ) : (
            <p className="muted">Not published or scheduled yet.</p>
          )}
        </div>
      </div>

      <h2 className="section-h">Preview per platform</h2>
      <div className="entries">
        {c.entries.map((e) => (
          <EntryCard key={e.id} e={e} />
        ))}
      </div>
    </section>
  )
}

function LiveDot({ live }: { live: boolean }) {
  return (
    <p className={`live ${live ? 'live--on' : ''}`} role="status">
      <span className="live__dot" aria-hidden="true" />
      {live ? 'Live · updating every 2 s' : 'Up to date'}
    </p>
  )
}

function PublishControls({ c, onDone }: { c: CampaignOut; onDone: () => void }) {
  const [when, setWhen] = useState(inAMinute)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string }>()
  const jobActive = c.jobs.some((j) => j.status === 'pending' || j.status === 'running')
  // accepted entries (have a platform post id) are skipped by the worker anyway
  const nothingLeft = c.entries.every((e) => e.status === 'published' || e.platform_post_id)

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true)
    setMsg(undefined)
    try {
      await fn()
      setMsg({ ok: true, text: ok })
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy(false)
      onDone()
    }
  }
  const schedule = (e: FormEvent) => {
    e.preventDefault()
    const at = new Date(when)
    if (Number.isNaN(at.getTime())) return setMsg({ ok: false, text: 'Pick a date and time.' })
    act(() => api.schedule(c.id, at.toISOString()), `Scheduled for ${at.toLocaleString()}.`)
  }
  const blocked = busy || jobActive || nothingLeft
  return (
    <div className="publish">
      <h2 className="h-sm">Publish</h2>
      <form className="schedule" onSubmit={schedule}>
        <div className="field field--inline">
          <label htmlFor="run-at">Publish at</label>
          <input id="run-at" type="datetime-local" step="1" value={when} onChange={(e) => setWhen(e.target.value)} required />
        </div>
        <div className="schedule__buttons">
          <button type="submit" className="btn" disabled={blocked}>
            Schedule
          </button>
          <span className="muted or">or</span>
          <button type="button" className="btn btn--primary" disabled={blocked} onClick={() => act(() => api.publish(c.id), 'Publish job queued.')}>
            Publish now
          </button>
        </div>
      </form>
      {jobActive && <p className="hint">A job is already pending or running. You can schedule again once it finishes.</p>}
      {!jobActive && nothingLeft && <p className="hint">Every platform has accepted this campaign. Nothing left to publish.</p>}
      {msg && (
        <p className={msg.ok ? 'flash flash--ok' : 'flash flash--error'} role={msg.ok ? 'status' : 'alert'}>
          {msg.text}
        </p>
      )}
    </div>
  )
}

function EntryCard({ e }: { e: EntryOut }) {
  const awaiting = e.status === 'publishing' && e.platform_post_id
  return (
    <article className="card entry" aria-label={`${PLATFORM_LABEL[e.platform]} entry`} data-platform={e.platform}>
      <header className="entry__head">
        <h3>{PLATFORM_LABEL[e.platform]}</h3>
        <StatusBadge status={e.status} />
      </header>
      <figure className="entry__img">
        <img src={mediaUrl(e.image_url)} width={e.image_width} height={e.image_height} alt={`Generated ${PLATFORM_LABEL[e.platform]} image`} loading="lazy" />
        <figcaption className="mono">
          {e.image_width}×{e.image_height}
        </figcaption>
      </figure>
      <p className="caption">{e.caption}</p>
      <dl className="kv kv--small">
        <dt>Attempts</dt>
        <dd className="mono" data-attempts={e.attempts}>{e.attempts}</dd>
        <dt>Platform post</dt>
        <dd className="mono">{e.platform_post_id ?? '—'}</dd>
        {e.last_error && (
          <>
            <dt>Last error</dt>
            <dd className="error-text">{e.last_error}</dd>
          </>
        )}
      </dl>
      {awaiting && (
        <p className="note">
          Accepted by the platform. <strong>Awaiting verified delivery</strong>: this shows published once a correctly signed webhook arrives.
        </p>
      )}
    </article>
  )
}
