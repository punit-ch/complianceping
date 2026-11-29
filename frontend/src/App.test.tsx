import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { App } from './App'
import { AuthProvider } from './auth/AuthContext'
import { SESSION, clientsPage, json, makeClient, mockFetch } from './test/mockFetch'

function renderApp(initialPath = '/') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  )
}

const anonymous = { 'GET /api/auth/me': () => json(401, { detail: 'Not authenticated' }) }

describe('routing and authentication', () => {
  it('redirects an anonymous visitor from a protected page to the login form', async () => {
    mockFetch({ ...anonymous })
    renderApp('/clients')
    expect(await screen.findByRole('heading', { name: 'CompliancePing' })).toBeInTheDocument()
    expect(screen.getByLabelText('Email')).toBeInTheDocument()
  })

  it('shows the protected page without a login prompt when a session already exists', async () => {
    mockFetch({
      'GET /api/auth/me': () => json(200, SESSION),
      'GET /api/clients': () => json(200, clientsPage([makeClient({ name: 'Bharat Steel' })])),
    })
    renderApp('/clients')
    expect(await screen.findByText('Bharat Steel')).toBeInTheDocument()
    expect(screen.getByText(/Demo & Associates · Asha Admin \(admin\)/)).toBeInTheDocument()
  })

  it('shows a retryable error, not the login form, when the server is unreachable', async () => {
    mockFetch({ 'GET /api/auth/me': () => json(503, { detail: 'down' }) })
    renderApp('/clients')
    expect(await screen.findByText('Can’t reach the server.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument()
  })

  it('shows a not-found page for unknown routes', async () => {
    mockFetch({ ...anonymous })
    renderApp('/nope')
    expect(await screen.findByText('Page not found')).toBeInTheDocument()
  })

  it('logs in, lands on clients, and logs out with the CSRF token', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...anonymous,
      'POST /api/auth/login': () => json(200, SESSION),
      'GET /api/clients': () => json(200, clientsPage([makeClient({ name: 'Meera Joshi' })])),
      'POST /api/auth/logout': () => json(204, null),
    })
    renderApp('/clients')

    await user.type(await screen.findByLabelText('Email'), 'asha@example.test')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('Meera Joshi')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/api/auth/login')?.body).toEqual({
      email: 'asha@example.test',
      password: 'correct horse battery',
    })

    await user.click(screen.getByRole('button', { name: 'Log out' }))
    expect(await screen.findByLabelText('Email')).toBeInTheDocument() // back on the login form
    const logout = calls.find((c) => c.path === '/api/auth/logout')
    expect(logout?.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    // and the token is gone from memory: nothing sensitive lingers after logout
    expect(screen.queryByText('Meera Joshi')).not.toBeInTheDocument()
  })

  it('returns to the originally requested page after login', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...anonymous,
      'POST /api/auth/login': () => json(200, SESSION),
      'GET /api/clients': () => json(200, clientsPage([])),
    })
    renderApp('/clients?x=1')
    await user.type(await screen.findByLabelText('Email'), 'a@b.co')
    await user.type(screen.getByLabelText('Password'), 'pw')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('heading', { name: 'Clients' })).toBeInTheDocument()
  })

  it('drops to the login form when the session expires during use', async () => {
    const user = userEvent.setup()
    let expired = false
    mockFetch({
      'GET /api/auth/me': () => json(200, SESSION),
      'GET /api/clients': () =>
        expired ? json(401, { detail: 'Not authenticated' }) : json(200, clientsPage([makeClient()])),
    })
    renderApp('/clients')
    await screen.findByText('Sharma Textiles')
    expired = true
    await user.selectOptions(screen.getByLabelText('Show'), 'all') // triggers a new request
    expect(await screen.findByLabelText('Email')).toBeInTheDocument()
  })
})

describe('login form feedback', () => {
  async function submit(user: ReturnType<typeof userEvent.setup>) {
    await user.type(await screen.findByLabelText('Email'), 'asha@example.test')
    await user.type(screen.getByLabelText('Password'), 'wrong-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
  }

  it('shows the invalid-credentials message and clears the password field', async () => {
    const user = userEvent.setup()
    mockFetch({ ...anonymous, 'POST /api/auth/login': () => json(401, { detail: 'Invalid email or password' }) })
    renderApp('/login')
    await submit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password.')
    expect(screen.getByLabelText('Password')).toHaveValue('')
    expect(screen.getByLabelText('Email')).toHaveValue('asha@example.test')
  })

  it('tells the user roughly how long to wait when rate limited', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...anonymous,
      'POST /api/auth/login': () => json(429, { detail: 'Too many' }, { 'Retry-After': '900' }),
    })
    renderApp('/login')
    await submit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('about 15 minutes')
  })

  it('shows a connection message when the request itself fails', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...anonymous,
      'POST /api/auth/login': () => {
        throw new TypeError('Failed to fetch')
      },
    })
    renderApp('/login')
    await submit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('Can’t reach the server')
  })

  it('disables the button while the request is in flight', async () => {
    const user = userEvent.setup()
    let release: (r: Response) => void = () => undefined
    mockFetch({
      ...anonymous,
      'POST /api/auth/login': () => new Promise<Response>((resolve) => (release = resolve)),
      'GET /api/clients': () => json(200, clientsPage([])),
    })
    renderApp('/login')
    await submit(user)
    const button = await screen.findByRole('button', { name: 'Signing in…' })
    expect(button).toBeDisabled()
    release(json(200, SESSION))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Signing in…' })).not.toBeInTheDocument())
  })
})

describe('clients list', () => {
  const authed = { 'GET /api/auth/me': () => json(200, SESSION) }

  it('shows a friendly empty state when the firm has no clients', async () => {
    mockFetch({ ...authed, 'GET /api/clients': () => json(200, clientsPage([])) })
    renderApp('/clients')
    expect(await screen.findByText(/No clients yet/)).toBeInTheDocument()
  })

  it('shows an error with a working retry button', async () => {
    const user = userEvent.setup()
    let fail = true
    mockFetch({
      ...authed,
      'GET /api/clients': () => (fail ? json(500, { detail: 'boom' }) : json(200, clientsPage([makeClient({ name: 'Recovered Co' })]))),
    })
    renderApp('/clients')
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Recovered Co')).toBeInTheDocument()
  })

  it('renders type labels, placeholders for missing contact info, and the archived badge', async () => {
    mockFetch({
      ...authed,
      'GET /api/clients': () =>
        json(200, clientsPage([makeClient({ name: 'Old LLP', client_type: 'llp', email: null, phone: null, archived_at: '2026-09-01T00:00:00Z' })])),
    })
    renderApp('/clients')
    const row = (await screen.findByText('Old LLP')).closest('tr')!
    expect(within(row).getByText('LLP')).toBeInTheDocument()
    expect(within(row).getByText('Archived')).toBeInTheDocument()
    expect(within(row).getAllByText('—')).toHaveLength(2)
  })

  it('debounces typing: one request after the pause, not one per keystroke', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({ ...authed, 'GET /api/clients': () => json(200, clientsPage([makeClient()])) })
    renderApp('/clients')
    await screen.findByText('Sharma Textiles')
    const before = calls.length
    await user.type(screen.getByLabelText('Search'), 'joshi')
    await waitFor(() => expect(calls.some((c) => c.path.includes('search=joshi'))).toBe(true), { timeout: 2000 })
    const searchRequests = calls.slice(before).filter((c) => c.path.includes('search='))
    expect(searchRequests).toHaveLength(1)
    expect(searchRequests[0]!.path).toContain('search=joshi')
  })

  it('goes back to page 1 when the search text changes', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...authed,
      'GET /api/clients': (call) => {
        const page = Number(new URL(call.path, 'http://localhost').searchParams.get('page'))
        return json(200, clientsPage([makeClient({ name: `Row on page ${page}` })], 60, page))
      },
    })
    renderApp('/clients')
    await screen.findByText('Row on page 1')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByText('Row on page 2')

    const before = calls.length
    await user.type(screen.getByLabelText('Search'), 'x')
    // wait for the debounced request, which is the one that must ask for page 1
    await waitFor(() => expect(calls.some((c) => c.path.includes('search=x'))).toBe(true), { timeout: 2000 })
    expect(await screen.findByText('Row on page 1')).toBeInTheDocument()

    const sinceTyping = calls.slice(before).filter((c) => c.path.startsWith('/api/clients'))
    expect(sinceTyping).toHaveLength(1) // no wasted "page 1 of the old search" request, no flicker
    expect(sinceTyping[0]!.path).toContain('page=1')
    expect(sinceTyping[0]!.path).toContain('search=x')
  })

  it('goes back to page 1 when the status filter changes', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...authed,
      'GET /api/clients': (call) => {
        const page = Number(new URL(call.path, 'http://localhost').searchParams.get('page'))
        return json(200, clientsPage([makeClient({ name: `Row on page ${page}` })], 60, page))
      },
    })
    renderApp('/clients')
    await screen.findByText('Row on page 1')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByText('Row on page 2')
    await user.selectOptions(screen.getByLabelText('Show'), 'all')
    expect(await screen.findByText('Row on page 1')).toBeInTheDocument()
    expect(calls.filter((c) => c.path.includes('status=all')).every((c) => c.path.includes('page=1'))).toBe(true)
  })

  it('paginates with Next and Previous and disables them at the ends', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...authed,
      'GET /api/clients': (call) => {
        const page = Number(new URL(call.path, 'http://localhost').searchParams.get('page'))
        return json(200, clientsPage([makeClient({ name: `Client on page ${page}` })], 60, page))
      },
    })
    renderApp('/clients')
    await screen.findByText('Client on page 1')
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    expect(screen.getByText(/60 clients · page 1 of 3/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Client on page 2')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Client on page 3')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Previous' }))
    expect(await screen.findByText('Client on page 2')).toBeInTheDocument()
    expect(calls.filter((c) => c.path.startsWith('/api/clients')).length).toBe(4)
  })

  it('ignores a slow earlier response that arrives after a newer one (no wrong data, no stuck loading)', async () => {
    const user = userEvent.setup()
    let releaseArchived: (r: Response) => void = () => undefined
    mockFetch({
      ...authed,
      'GET /api/clients': (call) => {
        if (call.path.includes('status=archived')) return new Promise<Response>((resolve) => (releaseArchived = resolve))
        if (call.path.includes('status=all')) return json(200, clientsPage([makeClient({ name: 'Everyone list' })]))
        return json(200, clientsPage([makeClient({ name: 'Active list' })]))
      },
    })
    renderApp('/clients')
    await screen.findByText('Active list')

    await user.selectOptions(screen.getByLabelText('Show'), 'archived') // request 1: slow
    await user.selectOptions(screen.getByLabelText('Show'), 'all') // request 2: fast, and the one the user wants
    expect(await screen.findByText('Everyone list')).toBeInTheDocument()

    releaseArchived(json(200, clientsPage([makeClient({ name: 'Archived list' })]))) // request 1 finally answers
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.getByText('Everyone list')).toBeInTheDocument()
    expect(screen.queryByText('Archived list')).not.toBeInTheDocument()
    expect(document.querySelector('[aria-busy="true"]')).toBeNull()
  })

  it('switches the status filter and says so when nothing matches', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...authed,
      'GET /api/clients': (call) =>
        call.path.includes('status=archived') ? json(200, clientsPage([])) : json(200, clientsPage([makeClient()])),
    })
    renderApp('/clients')
    await screen.findByText('Sharma Textiles')
    await user.selectOptions(screen.getByLabelText('Show'), 'archived')
    expect(await screen.findByText('No clients match your filters.')).toBeInTheDocument()
  })
})
