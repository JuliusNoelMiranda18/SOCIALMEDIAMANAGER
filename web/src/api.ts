// Typed client for the API (see README "How it works", or /docs on the running API).
export type Platform = 'instagram' | 'x'
export type EntryStatus = 'draft' | 'queued' | 'publishing' | 'published' | 'failed'
export type JobStatus = 'pending' | 'running' | 'done' | 'failed'

export interface PostOut { id: number; title: string; created_at: string }
export interface EntryOut {
  id: number; platform: Platform; caption: string; image_url: string
  image_width: number; image_height: number; status: EntryStatus; attempts: number
  last_error: string | null; platform_post_id: string | null
}
export interface JobOut {
  id: number; kind: string; campaign_id: number | null; run_at: string; status: JobStatus
  attempts: number; last_error: string | null; locked_until: string | null
}
export interface CampaignOut {
  id: number; post_id: number; brand_name: string | null; created_at: string
  entries: EntryOut[]; jobs: JobOut[]
}
export interface RateLimit { enabled: boolean; retry_after_seconds: number; count: number | null }
export interface Control { rate_limit: RateLimit; forged_signature: boolean }

export class ApiError extends Error {
  status: number
  fields: Record<string, string>
  constructor(status: number, message: string, fields: Record<string, string> = {}) {
    super(message)
    this.status = status
    this.fields = fields
  }
}

type Detail = string | { loc: (string | number)[]; msg: string }[] | undefined

async function request<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      method: init?.method ?? 'GET',
      headers: init?.body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: init?.body === undefined ? undefined : JSON.stringify(init.body),
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Is `make up` running?')
  }
  const data = await res.json().catch(() => undefined)
  if (res.ok) return data as T
  const detail: Detail = data?.detail
  if (Array.isArray(detail)) {
    const fields: Record<string, string> = {}
    for (const d of detail) fields[String(d.loc[d.loc.length - 1])] = d.msg
    throw new ApiError(res.status, detail.map((d) => d.msg).join('; '), fields)
  }
  if (res.status === 404) throw new ApiError(404, `Not found.${typeof detail === 'string' ? ` ${detail}` : ''}`)
  if (typeof detail === 'string') throw new ApiError(res.status, detail)
  const fallback =
    res.status === 409 ? 'A publish job is already pending or running for this campaign.'
    : [502, 503, 504].includes(res.status) ? 'Cannot reach the server. Is `make up` running?'
    : `Request failed (${res.status})`
  throw new ApiError(res.status, fallback)
}

export const api = {
  listPosts: () => request<PostOut[]>('/api/posts?limit=50'),
  createPost: (title: string, body: string) => request<PostOut>('/api/posts', { method: 'POST', body: { title, body } }),
  createCampaign: (post_id: number, platforms: Platform[], brand_name: string | null) =>
    request<CampaignOut>('/api/campaigns', { method: 'POST', body: { post_id, platforms, brand_name } }),
  getCampaign: (id: number) => request<CampaignOut>(`/api/campaigns/${id}`),
  listCampaigns: (postId: number) => request<CampaignOut[]>(`/api/campaigns?post_id=${postId}&limit=50`),
  publish: (id: number) => request<JobOut>(`/api/campaigns/${id}/publish`, { method: 'POST' }),
  schedule: (id: number, run_at: string) => request<JobOut>(`/api/campaigns/${id}/schedule`, { method: 'POST', body: { run_at } }),
  advanceTime: (seconds: number) => request<{ shifted: number }>('/api/_dev/advance-time', { method: 'POST', body: { seconds } }),
  getControl: () => request<Control>('/fake/_control'),
  setControl: (patch: Partial<{ rate_limit: Partial<RateLimit>; forged_signature: boolean }>) =>
    request<Control>('/fake/_control', { method: 'POST', body: patch }),
  resetFake: () => request<Control>('/fake/_control/reset', { method: 'POST' }),
}

// API datetimes are naive UTC.
export const parseUtc = (s: string) => new Date(s.endsWith('Z') ? s : `${s}Z`)
export const fmtTime = (s: string | null) =>
  s ? parseUtc(s).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'medium' }) : '—'
export const mediaUrl = (imageUrl: string) => `/api${imageUrl}`

export const isActive = (c: CampaignOut) =>
  c.entries.some((e) => e.status === 'queued' || e.status === 'publishing') ||
  c.jobs.some((j) => j.status === 'pending' || j.status === 'running')
