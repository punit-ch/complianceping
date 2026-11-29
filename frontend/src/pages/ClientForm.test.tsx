import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Client } from '../lib/types'
import { SESSION, clientsPage, json, makeClient, makeUser, mockFetch } from '../test/mockFetch'
import { renderApp } from '../test/render'

const SAM = makeUser({ id: 'u2', full_name: 'Sam Staff' })
const GONE = makeUser({ id: 'u3', full_name: 'Gone Guy', is_active: false })
const USERS = [makeUser({ id: 'u1', full_name: 'Asha Admin', role: 'admin' }), SAM, GONE]

const common = {
  'GET /api/auth/me': () => json(200, SESSION),
  'GET /api/users': () => json(200, USERS),
  'GET /api/clients': () => json(200, clientsPage([])),
  // the edit page also loads the compliance panel
  'GET /api/compliance-types': () => json(200, []),
  'GET /api/clients/c1/compliance-types': () => json(200, []),
}

describe('add client', () => {
  it('sends the entered values (blanks as null), then returns to the list with a confirmation', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({ ...common, 'POST /api/clients': () => json(201, makeClient()) })
    renderApp('/clients/new')

    await user.type(await screen.findByLabelText('Name'), '  Sharma Textiles ')
    await user.selectOptions(screen.getByLabelText('Type'), 'llp')
    await user.type(screen.getByLabelText('Email'), 'owner@sharma.example.com')
    await user.selectOptions(screen.getByLabelText('Assigned to'), 'u2')
    await user.click(screen.getByRole('button', { name: 'Add client' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Added Sharma Textiles.')
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.body).toEqual({
      name: 'Sharma Textiles', client_type: 'llp', email: 'owner@sharma.example.com',
      phone: null, notes: null, assigned_user_id: 'u2',
    })
    expect(post.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
  })

  it('refuses to submit without a client type even if the browser’s own validation is bypassed', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(common)
    renderApp('/clients/new')
    await user.type(await screen.findByLabelText('Name'), 'No Type Co')
    fireEvent.submit(screen.getByLabelText('Name').closest('form')!) // skips native "required" checks
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose a client type.')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('offers only active team members (plus Unassigned) as assignees', async () => {
    mockFetch(common)
    renderApp('/clients/new')
    const select = await screen.findByLabelText('Assigned to')
    const labels = Array.from(select.querySelectorAll('option')).map((o) => o.textContent)
    expect(labels).toEqual(['Unassigned', 'Asha Admin', 'Sam Staff'])
  })

  it('shows the server’s validation message and keeps what was typed', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...common,
      'POST /api/clients': () => json(422, { detail: [{ msg: 'Enter a valid email address' }] }),
    })
    renderApp('/clients/new')
    await user.type(await screen.findByLabelText('Name'), 'Sharma')
    await user.selectOptions(screen.getByLabelText('Type'), 'llp')
    await user.type(screen.getByLabelText('Email'), 'oops@x.y')
    await user.click(screen.getByRole('button', { name: 'Add client' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter a valid email address')
    expect(screen.getByLabelText('Name')).toHaveValue('Sharma')
    expect(screen.getByLabelText('Email')).toHaveValue('oops@x.y')
  })
})

describe('edit client', () => {
  const existing = (over: Partial<Client> = {}) =>
    makeClient({ id: 'c1', name: 'Old Name', client_type: 'company', email: 'a@x.example.com', ...over })

  it('loads the values and sends ONLY the changed field', async () => {
    const user = userEvent.setup()
    let current = existing()
    const { calls } = mockFetch({
      ...common,
      'GET /api/clients/c1': () => json(200, current),
      'PATCH /api/clients/c1': (call) => {
        current = { ...current, ...(call.body as object), updated_at: '2026-10-02T00:00:00Z' }
        return json(200, current)
      },
    })
    renderApp('/clients/c1')
    const name = await screen.findByLabelText('Name')
    expect(name).toHaveValue('Old Name')
    expect(screen.getByLabelText('Type')).toHaveValue('company')

    await user.clear(name)
    await user.type(name, 'New Name')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))

    expect(await screen.findByText('Saved.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ name: 'New Name' })
    expect(screen.getByRole('heading', { name: 'New Name' })).toBeInTheDocument()
  })

  it('does not call the server when nothing changed', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({ ...common, 'GET /api/clients/c1': () => json(200, existing()) })
    renderApp('/clients/c1')
    await user.click(await screen.findByRole('button', { name: 'Save changes' }))
    expect(await screen.findByText('No changes to save.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('clears an optional field by sending null', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...common,
      'GET /api/clients/c1': () => json(200, existing()),
      'PATCH /api/clients/c1': () => json(200, existing({ email: null })),
    })
    renderApp('/clients/c1')
    await user.clear(await screen.findByLabelText('Email'))
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ email: null })
  })

  it('archives, shows a read-only banner, and restores', async () => {
    const user = userEvent.setup()
    let current = existing()
    const { calls } = mockFetch({
      ...common,
      'GET /api/clients/c1': () => json(200, current),
      'POST /api/clients/c1/archive': () => {
        current = { ...current, archived_at: '2026-10-02T00:00:00Z', updated_at: '2026-10-02T00:00:00Z' }
        return json(200, current)
      },
      'POST /api/clients/c1/restore': () => {
        current = { ...current, archived_at: null, updated_at: '2026-10-03T00:00:00Z' }
        return json(200, current)
      },
    })
    renderApp('/clients/c1')
    await user.click(await screen.findByRole('button', { name: 'Archive client' }))

    expect(await screen.findByText(/This client is archived/)).toBeInTheDocument()
    expect(screen.getByLabelText('Name')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save changes' })).not.toBeInTheDocument()
    expect(calls.find((c) => c.path.endsWith('/archive'))!.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)

    await user.click(screen.getByRole('button', { name: 'Restore' }))
    await waitFor(() => expect(screen.getByLabelText('Name')).toBeEnabled())
    expect(screen.queryByText(/This client is archived/)).not.toBeInTheDocument()
  })

  it('says "Client not found" for a missing or other firm’s client', async () => {
    mockFetch({ ...common, 'GET /api/clients/zzz': () => json(404, { detail: 'Client not found' }) })
    renderApp('/clients/zzz')
    expect(await screen.findByText('Client not found')).toBeInTheDocument()
  })

  it('shows a conflict message if the server refuses an edit', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...common,
      'GET /api/clients/c1': () => json(200, existing()),
      'PATCH /api/clients/c1': () => json(409, { detail: 'Client is archived; restore it before editing' }),
    })
    renderApp('/clients/c1')
    await user.type(await screen.findByLabelText('Notes'), 'x')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('restore it before editing')
  })
})

describe('navigation from the list', () => {
  it('links to add, import, and each client’s page', async () => {
    mockFetch({ ...common, 'GET /api/clients': () => json(200, clientsPage([makeClient({ id: 'c9', name: 'Linked Co' })])) })
    renderApp('/clients')
    expect(await screen.findByRole('link', { name: 'Linked Co' })).toHaveAttribute('href', '/clients/c9')
    expect(screen.getByRole('link', { name: 'Add client' })).toHaveAttribute('href', '/clients/new')
    expect(screen.getByRole('link', { name: 'Import CSV' })).toHaveAttribute('href', '/clients/import')
  })
})
