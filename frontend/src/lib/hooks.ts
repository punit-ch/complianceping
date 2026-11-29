import { useEffect, useEffectEvent, useState } from 'react'

export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

export type AsyncState<T> =
  | { status: 'loading' }
  | { status: 'error'; error: unknown }
  | { status: 'ready'; data: T }

/**
 * Loads data when `key` (which resource) or `reloadToken` (refresh the same resource) changes.
 *
 * Results are tagged with the key they belong to, so "loading" is derived (no synchronous state
 * updates in the effect). A change of `key` shows "loading" (never another resource's data), but
 * a change of `reloadToken` keeps showing the previous data until the fresh data arrives, so a
 * page does not blank out, and lose what the user is typing, after every save.
 */
export function useAsync<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  key: string,
  reloadToken = 0,
): AsyncState<T> {
  const [result, setResult] = useState<{ key: string; token: number; data?: T; error?: unknown; failed: boolean } | null>(null)
  const load = useEffectEvent(loader) // always the latest loader, without re-running the effect

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResult({ key, token: reloadToken, data, failed: false })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setResult({ key, token: reloadToken, error, failed: true })
      })
    return () => controller.abort()
  }, [key, reloadToken])

  if (result?.key !== key) return { status: 'loading' }
  if (result.failed) {
    // A retry (new token) shows "loading" until it resolves, instead of the old error.
    return result.token === reloadToken ? { status: 'error', error: result.error } : { status: 'loading' }
  }
  return { status: 'ready', data: result.data as T }
}
