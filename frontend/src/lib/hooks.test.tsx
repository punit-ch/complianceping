import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useAsync } from './hooks'

function deferred<T>() {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

describe('useAsync', () => {
  it('starts loading, then becomes ready with the data', async () => {
    const { result } = renderHook(() => useAsync(async () => 'hello', 'k'))
    expect(result.current.status).toBe('loading')
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'hello' }))
  })

  it('reports errors', async () => {
    const { result } = renderHook(() => useAsync(async () => { throw new Error('nope') }, 'k'))
    await waitFor(() => expect(result.current.status).toBe('error'))
  })

  it('NEVER shows one resource’s data under another resource’s key', async () => {
    const second = deferred<string>()
    const { result, rerender } = renderHook(({ k }) => useAsync(async () => (k === 'a' ? 'data for A' : second.promise), k), {
      initialProps: { k: 'a' },
    })
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'data for A' }))

    rerender({ k: 'b' }) // a different resource
    expect(result.current.status).toBe('loading') // must not display A's data as if it were B's
    await act(async () => second.resolve('data for B'))
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'data for B' }))
  })

  it('keeps showing the previous data while the SAME resource reloads (no blanking)', async () => {
    const reload = deferred<string>()
    let calls = 0
    const { result, rerender } = renderHook(({ token }) => useAsync(async () => (++calls === 1 ? 'first' : reload.promise), 'k', token), {
      initialProps: { token: 0 },
    })
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'first' }))

    rerender({ token: 1 })
    expect(result.current).toEqual({ status: 'ready', data: 'first' }) // still there while refreshing
    await act(async () => reload.resolve('second'))
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'second' }))
  })

  it('shows loading (not the old error) while a retry is in flight', async () => {
    const retry = deferred<string>()
    let calls = 0
    const { result, rerender } = renderHook(({ token }) => useAsync(async () => { if (++calls === 1) throw new Error('boom'); return retry.promise }, 'k', token), {
      initialProps: { token: 0 },
    })
    await waitFor(() => expect(result.current.status).toBe('error'))
    rerender({ token: 1 })
    expect(result.current.status).toBe('loading')
    await act(async () => retry.resolve('ok'))
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'ok' }))
  })

  it('ignores a response that arrives after the key has changed', async () => {
    const slowA = deferred<string>()
    const { result, rerender } = renderHook(({ k }) => useAsync(async () => (k === 'a' ? slowA.promise : 'B'), k), { initialProps: { k: 'a' } })
    rerender({ k: 'b' })
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', data: 'B' }))
    await act(async () => slowA.resolve('late A'))
    expect(result.current).toEqual({ status: 'ready', data: 'B' }) // the stale answer did not overwrite it
  })
})
