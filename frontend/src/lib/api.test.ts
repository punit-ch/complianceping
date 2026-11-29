import { describe, expect, it, vi } from 'vitest'
import { ApiError, api, setCsrfToken, setUnauthorizedHandler } from './api'
import { SESSION, json, mockFetch } from '../test/mockFetch'

describe('api client', () => {
  it('does not send a CSRF header on GET requests', async () => {
    setCsrfToken('tok')
    const { calls } = mockFetch({ 'GET /api/auth/me': () => json(200, SESSION) })
    await api.me()
    expect(calls[0]?.headers.has('X-CSRF-Token')).toBe(false)
  })

  it('sends the CSRF token on state-changing requests once it is known', async () => {
    const { calls } = mockFetch({ 'POST /api/auth/logout': () => json(204, null) })
    setCsrfToken('tok-123')
    await api.logout()
    expect(calls[0]?.headers.get('X-CSRF-Token')).toBe('tok-123')
  })

  it('returns undefined for 204 responses', async () => {
    mockFetch({ 'POST /api/auth/logout': () => json(204, null) })
    await expect(api.logout()).resolves.toBeUndefined()
  })

  it('turns a FastAPI detail string into ApiError.message', async () => {
    mockFetch({ 'POST /api/auth/login': () => json(401, { detail: 'Invalid email or password' }) })
    await expect(api.login('a@b.c', 'x')).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      message: 'Invalid email or password',
    })
  })

  it('joins validation error messages from a detail array', async () => {
    mockFetch({
      'POST /api/auth/login': () => json(422, { detail: [{ msg: 'Field required' }, { msg: 'Too short' }] }),
    })
    await expect(api.login('', '')).rejects.toThrow('Field required; Too short')
  })

  it('falls back to a generic message when the body is not JSON', async () => {
    mockFetch({ 'GET /api/auth/me': () => new Response('<html>Bad gateway</html>', { status: 502 }) })
    await expect(api.me()).rejects.toThrow('Request failed (502)')
  })

  it('exposes Retry-After on 429 responses', async () => {
    mockFetch({
      'POST /api/auth/login': () => json(429, { detail: 'Too many' }, { 'Retry-After': '900' }),
    })
    const error = await api.login('a@b.c', 'x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).retryAfterSeconds).toBe(900)
  })

  it('notifies the unauthorized handler when a protected request returns 401', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    mockFetch({ 'GET /api/clients': () => json(401, { detail: 'Not authenticated' }) })
    await expect(api.listClients({ search: '', status: 'active', page: 1, pageSize: 25 })).rejects.toThrow()
    expect(handler).toHaveBeenCalledOnce()
  })

  it('does NOT trigger the unauthorized handler for failed logins or the initial /me check', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    mockFetch({
      'POST /api/auth/login': () => json(401, { detail: 'Invalid email or password' }),
      'GET /api/auth/me': () => json(401, { detail: 'Not authenticated' }),
    })
    await api.login('a@b.c', 'x').catch(() => undefined)
    await api.me().catch(() => undefined)
    expect(handler).not.toHaveBeenCalled()
  })

  it('builds the client list query with trimmed search and paging', async () => {
    const { calls } = mockFetch({ 'GET /api/clients': () => json(200, { items: [], total: 0, page: 2, page_size: 10 }) })
    await api.listClients({ search: '  joshi ', status: 'archived', page: 2, pageSize: 10 })
    const url = new URL(calls[0]!.path, 'http://localhost')
    expect(url.searchParams.get('search')).toBe('joshi')
    expect(url.searchParams.get('status')).toBe('archived')
    expect(url.searchParams.get('page')).toBe('2')
    expect(url.searchParams.get('page_size')).toBe('10')
  })

  it('omits the search parameter when it is blank', async () => {
    const { calls } = mockFetch({ 'GET /api/clients': () => json(200, { items: [], total: 0, page: 1, page_size: 25 }) })
    await api.listClients({ search: '   ', status: 'active', page: 1, pageSize: 25 })
    expect(new URL(calls[0]!.path, 'http://localhost').searchParams.has('search')).toBe(false)
  })
})
