import { useState, type FormEvent } from 'react'
import { api, ApiError, type Platform } from '../api'
import { PlatformPicker } from '../components/ui'

type Errors = Partial<Record<'title' | 'body' | 'platforms' | 'brand_name' | 'form', string>>

export function NewCampaign() {
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [platforms, setPlatforms] = useState<Platform[]>(['instagram', 'x'])
  const [brand, setBrand] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const errs: Errors = {}
    if (!title.trim()) errs.title = 'Give the post a title.'
    else if (title.length > 200) errs.title = 'Keep the title to 200 characters or fewer.'
    if (!body.trim()) errs.body = 'Write the post body.'
    if (!platforms.length) errs.platforms = 'Pick at least one platform.'
    if (brand.length > 60) errs.brand_name = 'Keep the brand to 60 characters or fewer.'
    setErrors(errs)
    if (Object.keys(errs).length) return
    setBusy(true)
    try {
      const post = await api.createPost(title.trim(), body)
      const campaign = await api.createCampaign(post.id, platforms, brand.trim() || null)
      window.location.hash = `/campaigns/${campaign.id}`
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) setErrors({ ...err.fields, form: 'The server rejected some fields.' })
      else setErrors({ form: err instanceof Error ? err.message : String(err) })
      setBusy(false)
    }
  }

  const describe = (k: keyof Errors) => (errors[k] ? `${k}-error` : undefined)
  return (
    <section aria-labelledby="new-h" className="narrow">
      <div className="page-head">
        <h1 id="new-h">New campaign</h1>
      </div>
      <p className="muted lede">Write a post once. We generate an image and a caption for each platform for you to preview.</p>
      <form onSubmit={submit} noValidate className="card form">
        {errors.form && (
          <p className="banner banner--error" role="alert">
            {errors.form}
          </p>
        )}
        <div className="field">
          <label htmlFor="title">Title</label>
          <input id="title" value={title} onChange={(e) => setTitle(e.target.value)} aria-invalid={!!errors.title} aria-describedby={describe('title')} />
          {errors.title && <p className="field__error" id="title-error">{errors.title}</p>}
        </div>
        <div className="field">
          <label htmlFor="body">Body</label>
          <textarea id="body" rows={6} value={body} onChange={(e) => setBody(e.target.value)} aria-invalid={!!errors.body} aria-describedby={describe('body')} />
          {errors.body && <p className="field__error" id="body-error">{errors.body}</p>}
        </div>
        <PlatformPicker value={platforms} onChange={setPlatforms} error={errors.platforms} />
        <div className="field">
          <label htmlFor="brand">
            Brand <span className="muted">(optional)</span>
          </label>
          <input id="brand" value={brand} onChange={(e) => setBrand(e.target.value)} aria-invalid={!!errors.brand_name} aria-describedby={describe('brand_name')} />
          {errors.brand_name && <p className="field__error" id="brand_name-error">{errors.brand_name}</p>}
        </div>
        <div className="actions">
          <button type="submit" className="btn btn--primary" disabled={busy}>
            {busy ? 'Generating…' : 'Create campaign'}
          </button>
          <a className="btn btn--ghost" href="#/">
            Cancel
          </a>
        </div>
      </form>
    </section>
  )
}
