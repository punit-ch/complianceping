import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { UserDetail } from '../lib/types'
import { SESSION, STAFF_SESSION, clientsPage, json, makeUser, mockFetch } from '../test/mockFetch'
import { renderApp } from '../test/render'

const ME = makeUser({ id: 'u1', email: 'asha@example.test', full_name: 'Asha Admin', role: 'admin' })
const SAM = makeUser({ id: 'u2', full_name: 'Sam Staff' })

/** A tiny in-memory "server" so list reloads reflect earlier mutations. */
function teamServer(initial: UserDetail[] = [ME, SAM]) {
  const users = [...initial]
  const routes = {
    'GET /api/auth/me': () => json(200, SESSION),
    'GET /api/clients': () => json(200, clientsPage([])),
    'GET /api/users': () => json(200, users),
  }
  return { users, routes }
}

describe('team page access', () => {
  it('shows the Team link to admins and the page lists the firm’s users', async () => {
    mockFetch(teamServer().routes)
    renderApp('/clients')
    expect(await screen.findByRole('link', { name: 'Team' })).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('link', { name: 'Team' }))
    expect(await screen.findByText('Sam Staff')).toBeInTheDocument()
    expect(screen.getByText('(you)')).toBeInTheDocument()
  })

  it('hides the Team link from staff and blocks the page without ever requesting the user list', async () => {
    const { calls } = mockFetch({
      'GET /api/auth/me': () => json(200, STAFF_SESSION),
      'GET /api/clients': () => json(200, clientsPage([])),
    })
    renderApp('/team')
    expect(await screen.findByText('Administrator access required')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Team' })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path === '/api/users')).toBe(false)
  })

  it('does not let you deactivate or reset your own account from the list', async () => {
    mockFetch(teamServer().routes)
    renderApp('/team')
    const myRow = (await screen.findByText('Asha Admin')).closest('tr')!
    expect(within(myRow).getByRole('button', { name: 'Deactivate' })).toBeDisabled()
    expect(within(myRow).queryByRole('button', { name: 'Reset password' })).not.toBeInTheDocument()
  })
})

describe('adding a team member', () => {
  async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>, pw = 'a-long-temp-password') {
    await user.type(await screen.findByLabelText('Full name'), 'Nita New')
    await user.type(screen.getByLabelText('Email'), 'nita@example.test')
    await user.selectOptions(screen.getByLabelText('Role'), 'admin')
    await user.type(screen.getByLabelText('Temporary password'), pw)
    await user.click(screen.getByRole('button', { name: 'Add team member' }))
  }

  it('posts the details with the CSRF token, shows the new person, and clears the form', async () => {
    const user = userEvent.setup()
    const server = teamServer()
    const { calls } = mockFetch({
      ...server.routes,
      'POST /api/users': (call) => {
        const b = call.body as { email: string; full_name: string; role: 'admin' | 'staff' }
        server.users.push(makeUser({ id: 'u3', email: b.email, full_name: b.full_name, role: b.role }))
        return json(201, server.users.at(-1))
      },
    })
    renderApp('/team')
    await fillAndSubmit(user)

    expect(await screen.findByText('nita@example.test')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Added Nita New')
    const post = calls.find((c) => c.method === 'POST' && c.path === '/api/users')!
    expect(post.body).toEqual({ email: 'nita@example.test', full_name: 'Nita New', role: 'admin', password: 'a-long-temp-password' })
    expect(post.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(screen.getByLabelText('Full name')).toHaveValue('')
    expect(screen.getByLabelText('Temporary password')).toHaveValue('')
  })

  it('keeps what you typed but clears the password when the server refuses', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...teamServer().routes,
      'POST /api/users': () => json(409, { detail: 'That email address is already registered' }),
    })
    renderApp('/team')
    await fillAndSubmit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent('already registered')
    expect(screen.getByLabelText('Email')).toHaveValue('nita@example.test')
    expect(screen.getByLabelText('Temporary password')).toHaveValue('')
  })

  it('never renders the temporary password as visible text', async () => {
    mockFetch(teamServer().routes)
    renderApp('/team')
    expect(await screen.findByLabelText('Temporary password')).toHaveAttribute('type', 'password')
  })
})

describe('changing existing users', () => {
  it('deactivates a user with a PATCH and shows the new status after reloading', async () => {
    const user = userEvent.setup()
    const server = teamServer()
    const { calls } = mockFetch({
      ...server.routes,
      'PATCH /api/users/u2': (call) => {
        Object.assign(server.users[1]!, call.body)
        return json(200, server.users[1])
      },
    })
    renderApp('/team')
    const row = (await screen.findByText('Sam Staff')).closest('tr')!
    await user.click(within(row).getByRole('button', { name: 'Deactivate' }))

    expect(await screen.findByRole('button', { name: 'Reactivate' })).toBeInTheDocument()
    expect(within(row).getByText('Inactive')).toBeInTheDocument()
    const patch = calls.find((c) => c.method === 'PATCH')!
    expect(patch.body).toEqual({ is_active: false })
    expect(patch.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
  })

  it('reactivates an inactive user by sending is_active: true', async () => {
    const user = userEvent.setup()
    const server = teamServer([ME, makeUser({ id: 'u2', full_name: 'Sam Staff', is_active: false })])
    const { calls } = mockFetch({
      ...server.routes,
      'PATCH /api/users/u2': (call) => {
        Object.assign(server.users[1]!, call.body)
        return json(200, server.users[1])
      },
    })
    renderApp('/team')
    const row = (await screen.findByText('Sam Staff')).closest('tr')!
    expect(within(row).getByText('Inactive')).toBeInTheDocument()
    await user.click(within(row).getByRole('button', { name: 'Reactivate' }))

    expect(await within(row).findByText('Active')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ is_active: true })
  })

  it('changes a role through the dropdown', async () => {
    const user = userEvent.setup()
    const server = teamServer()
    const { calls } = mockFetch({
      ...server.routes,
      'PATCH /api/users/u2': (call) => {
        Object.assign(server.users[1]!, call.body)
        return json(200, server.users[1])
      },
    })
    renderApp('/team')
    await user.selectOptions(await screen.findByLabelText('Role for Sam Staff'), 'admin')
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ role: 'admin' })
    await waitFor(() => expect(screen.getByLabelText('Role for Sam Staff')).toHaveValue('admin'))
  })

  it('shows the server’s explanation and snaps the UI back when a rule blocks the change', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...teamServer().routes,
      'PATCH /api/users/u1': () => json(409, { detail: 'The firm must keep at least one active administrator' }),
    })
    renderApp('/team')
    await user.selectOptions(await screen.findByLabelText('Role for Asha Admin'), 'staff')
    expect(await screen.findByRole('alert')).toHaveTextContent('at least one active administrator')
    await waitFor(() => expect(screen.getByLabelText('Role for Asha Admin')).toHaveValue('admin')) // resynced
  })

  it('resets a password: opens a form, posts the new password, and closes it', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...teamServer().routes,
      'POST /api/users/u2/reset-password': () => json(204, null),
    })
    renderApp('/team')
    const row = (await screen.findByText('Sam Staff')).closest('tr')!
    await user.click(within(row).getByRole('button', { name: 'Reset password' }))
    await user.type(screen.getByLabelText('New password for Sam Staff'), 'another-long-password')
    await user.click(within(row).getByRole('button', { name: 'Save' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Password reset for Sam Staff')
    const post = calls.find((c) => c.path.endsWith('/reset-password'))!
    expect(post.body).toEqual({ new_password: 'another-long-password' })
    expect(post.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(screen.queryByLabelText('New password for Sam Staff')).not.toBeInTheDocument()
  })

  it('cancel closes the reset form without sending anything', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(teamServer().routes)
    renderApp('/team')
    const row = (await screen.findByText('Sam Staff')).closest('tr')!
    await user.click(within(row).getByRole('button', { name: 'Reset password' }))
    await user.click(within(row).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByLabelText('New password for Sam Staff')).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('offers a retry when the team cannot be loaded', async () => {
    const user = userEvent.setup()
    let fail = true
    const server = teamServer()
    mockFetch({ ...server.routes, 'GET /api/users': () => (fail ? json(500, { detail: 'boom' }) : json(200, server.users)) })
    renderApp('/team')
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Sam Staff')).toBeInTheDocument()
  })
})
