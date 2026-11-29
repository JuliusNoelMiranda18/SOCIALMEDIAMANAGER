import { useState, type FormEvent } from 'react'
import { api, fmtTime, isActive, type Platform } from '../api'
import { Empty, ErrorState, JobBadge, Loading, PLATFORM_LABEL, PlatformPicker, StatusBadge } from '../components/ui'
import { usePolled } from '../hooks'

export function PostHistory({ postId }: { postId: number }) {
  const posts = usePolled(api.listPosts)
  const list = usePolled(() => api.listCampaigns(postId), (cs) => cs.some(isActive))
  const title = posts.data?.find((p) => p.id === postId)?.title
  const live = !!list.data?.some(isActive)

  return (
    <section aria-labelledby="history-h">
      <div className="page-head">
        <div>
          <nav aria-label="Breadcrumb" className="crumbs">
            <a href="#/">Posts</a>
            <span aria-hidden="true">/</span>
            <span aria-current="page">Post #{postId}</span>
          </nav>
          <h1 id="history-h">{title ?? `Post #${postId}`}</h1>
          <p className="muted">Publish history: every campaign made from this post.</p>
        </div>
        {live && (
          <p className="live live--on" role="status">
            <span className="live__dot" aria-hidden="true" /> Live · updating every 2 s
          </p>
        )}
      </div>

      <NewCampaignForPost postId={postId} />

      {list.loading && !list.data ? (
        <Loading what="history" />
      ) : list.error && !list.data ? (
        <ErrorState message={list.error} onRetry={list.reload} />
      ) : !list.data?.length ? (
        <Empty>
          <p>No campaigns for this post yet (or the post does not exist).</p>
        </Empty>
      ) : (
        list.data.map((c) => {
          const job = c.jobs[0]
          return (
            <article key={c.id} className="card history" aria-label={`Campaign ${c.id}`}>
              <header className="history__head">
                <h2 className="h-sm">
                  <a href={`#/campaigns/${c.id}`}>Campaign #{c.id}</a>
                </h2>
                <span className="muted mono">{fmtTime(c.created_at)}</span>
                {c.brand_name && <span className="muted">Brand {c.brand_name}</span>}
                <span className="history__job">
                  {job ? (
                    <>
                      <JobBadge status={job.status} /> <span className="muted mono">run {fmtTime(job.run_at)} · {job.attempts} att.</span>
                    </>
                  ) : (
                    <span className="muted">no job yet</span>
                  )}
                </span>
              </header>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Platform</th>
                      <th scope="col">Status</th>
                      <th scope="col">Attempts</th>
                      <th scope="col">Platform post</th>
                      <th scope="col">Last error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {c.entries.map((e) => (
                      <tr key={e.id} data-platform={e.platform}>
                        <td>{PLATFORM_LABEL[e.platform]}</td>
                        <td>
                          <StatusBadge status={e.status} />
                          {e.status === 'publishing' && e.platform_post_id && <span className="sub">awaiting verified delivery</span>}
                        </td>
                        <td className="mono">{e.attempts}</td>
                        <td className="mono">{e.platform_post_id ?? '—'}</td>
                        <td className={e.last_error ? 'error-text' : 'muted'}>{e.last_error ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          )
        })
      )}
    </section>
  )
}

function NewCampaignForPost({ postId }: { postId: number }) {
  const [platforms, setPlatforms] = useState<Platform[]>(['instagram', 'x'])
  const [brand, setBrand] = useState('')
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (!platforms.length) return setError('Pick at least one platform.')
    setBusy(true)
    setError(undefined)
    try {
      const c = await api.createCampaign(postId, platforms, brand.trim() || null)
      window.location.hash = `/campaigns/${c.id}`
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      setBusy(false)
    }
  }
  return (
    <details className="card disclosure">
      <summary>New campaign from this post</summary>
      <form onSubmit={submit} className="form form--row" noValidate>
        <PlatformPicker value={platforms} onChange={setPlatforms} />
        <div className="field">
          <label htmlFor="brand-again">
            Brand <span className="muted">(optional)</span>
          </label>
          <input id="brand-again" value={brand} maxLength={60} onChange={(e) => setBrand(e.target.value)} />
        </div>
        <button type="submit" className="btn btn--primary" disabled={busy}>
          {busy ? 'Generating…' : 'Create campaign'}
        </button>
        {error && <p className="flash flash--error" role="alert">{error}</p>}
      </form>
    </details>
  )
}
