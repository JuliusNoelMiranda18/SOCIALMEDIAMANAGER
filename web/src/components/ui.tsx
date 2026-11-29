import type { ReactNode } from 'react'
import type { EntryStatus, JobStatus, Platform } from '../api'

type Shape = 'empty' | 'quarter' | 'half' | 'full' | 'cross'
const ENTRY_SHAPE: Record<EntryStatus, Shape> = { draft: 'empty', queued: 'quarter', publishing: 'half', published: 'full', failed: 'cross' }
const JOB_SHAPE: Record<JobStatus, Shape> = { pending: 'quarter', running: 'half', done: 'full', failed: 'cross' }

/** A second, shape-based cue next to the colour, so status never relies on colour alone. */
function StatusIcon({ shape }: { shape: Shape }) {
  return (
    <svg className="badge__icon" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
      {shape === 'cross' ? (
        <path d="M3 3l6 6M9 3l-6 6" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" />
      ) : (
        <>
          <circle cx="6" cy="6" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
          {shape === 'quarter' && <path d="M6 6V1.5A4.5 4.5 0 0 1 10.5 6Z" fill="currentColor" />}
          {shape === 'half' && <path d="M6 1.5a4.5 4.5 0 0 1 0 9Z" fill="currentColor" />}
          {shape === 'full' && <circle cx="6" cy="6" r="4.5" fill="currentColor" />}
        </>
      )}
    </svg>
  )
}

/** Status as colour + glyph + text: never colour alone. */
export function StatusBadge({ status }: { status: EntryStatus }) {
  return (
    <span key={status} className={`badge badge--${status}`} data-status={status}>
      <StatusIcon shape={ENTRY_SHAPE[status]} />
      {status}
    </span>
  )
}

export function JobBadge({ status }: { status: JobStatus }) {
  const tone = { pending: 'queued', running: 'publishing', done: 'published', failed: 'failed' }[status]
  return (
    <span key={status} className={`badge badge--${tone}`} data-job-status={status}>
      <StatusIcon shape={JOB_SHAPE[status]} />
      job {status}
    </span>
  )
}

export const PLATFORM_LABEL: Record<Platform, string> = { instagram: 'Instagram', x: 'X' }

export function Loading({ what }: { what: string }) {
  return (
    <p className="state state--loading" role="status">
      <span className="spinner" aria-hidden="true" /> Loading {what}…
    </p>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state state--error" role="alert">
      <p>
        <strong>Something went wrong.</strong> {message}
      </p>
      {onRetry && (
        <button type="button" className="btn btn--ghost" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="state state--empty">{children}</div>
}

export function PlatformPicker({ value, onChange, error }: { value: Platform[]; onChange: (v: Platform[]) => void; error?: string }) {
  const toggle = (p: Platform) => onChange(value.includes(p) ? value.filter((x) => x !== p) : [...value, p])
  return (
    <fieldset className="field" aria-describedby={error ? 'platforms-error' : undefined}>
      <legend>Platforms</legend>
      <div className="checks">
        {(['instagram', 'x'] as Platform[]).map((p) => (
          <label key={p} className="check">
            <input type="checkbox" checked={value.includes(p)} onChange={() => toggle(p)} />
            {PLATFORM_LABEL[p]}
          </label>
        ))}
      </div>
      {error && (
        <p className="field__error" id="platforms-error">
          {error}
        </p>
      )}
    </fieldset>
  )
}
