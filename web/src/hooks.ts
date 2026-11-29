import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'

/** Only network (0) and server/gateway (5xx) errors are worth retrying; a 4xx will not change. */
const retryable = (e: unknown) => e instanceof ApiError && (e.status === 0 || e.status >= 500)

export interface Loaded<T> {
  data: T | undefined
  error: string | undefined
  loading: boolean
  reload: () => void
}

/** Load once, then re-fetch every `intervalMs` while `keepPolling(data)` is true. Stops on unmount.
 *  Network/5xx errors retry with backoff (2× interval, doubling, max 30 s); 4xx errors stop until `reload`. */
export function usePolled<T>(fetcher: () => Promise<T>, keepPolling: (d: T) => boolean = () => false, intervalMs = 2000): Loaded<T> {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<string>()
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const fetchRef = useRef(fetcher)
  const pollRef = useRef(keepPolling)
  fetchRef.current = fetcher
  pollRef.current = keepPolling

  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    const run = async () => {
      try {
        const d = await fetchRef.current()
        if (!alive) return
        setData(d)
        setError(undefined)
        failures = 0
        if (pollRef.current(d)) timer = setTimeout(run, intervalMs)
      } catch (e) {
        if (!alive) return
        setError(e instanceof Error ? e.message : String(e))
        if (retryable(e)) {
          timer = setTimeout(run, Math.min(intervalMs * 2 ** ++failures, 30_000)) // error banner stays until it recovers
        }
      } finally {
        if (alive) setLoading(false)
      }
    }
    run()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [tick, intervalMs])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, error, loading, reload }
}

export function useHashRoute(): string {
  const [hash, setHash] = useState(() => window.location.hash.slice(1) || '/')
  useEffect(() => {
    const on = () => setHash(window.location.hash.slice(1) || '/')
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return hash
}
