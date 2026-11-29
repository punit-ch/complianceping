import { fireEvent, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { SESSION, STAFF_SESSION, clientsPage, json, mockFetch } from '../test/mockFetch'
import { renderApp } from '../test/render'

const base = {
  'GET /api/auth/me': () => json(200, SESSION),
  'GET /api/clients': () => json(200, clientsPage([])),
  'GET /api/firm/settings': () => json(200, { name: 'Demo & Associates', timezone: 'Asia/Kolkata', due_soon_days: 7 }),
}

async function fill(user: ReturnType<typeof userEvent.setup>, current: string, next: string, confirm = next) {
  await user.type(await screen.findByLabelText('Current password'), current)
  await user.type(screen.getByLabelText('New password'), next)
  await user.type(screen.getByLabelText('Confirm new password'), confirm)
  await user.click(screen.getByRole('button', { name: 'Change password' }))
}

describe('change password', () => {
  it('sends the passwords with the CSRF token, confirms, and clears the fields', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({ ...base, 'POST /api/auth/change-password': () => json(204, null) })
    renderApp('/account')
    await fill(user, 'old-password-123', 'brand-new-password-1')

    expect(await screen.findByRole('status')).toHaveTextContent('Password changed')
    const post = calls.find((c) => c.path === '/api/auth/change-password')!
    expect(post.body).toEqual({ current_password: 'old-password-123', new_password: 'brand-new-password-1' })
    expect(post.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(screen.getByLabelText('Current password')).toHaveValue('')
    expect(screen.getByLabelText('New password')).toHaveValue('')
  })

  it('catches a mismatch or a too-short password in the browser, without a request', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(base)
    renderApp('/account')
    await fill(user, 'old-password-123', 'brand-new-password-1', 'something-different-1')
    expect(await screen.findByRole('alert')).toHaveTextContent('do not match')

    await user.clear(screen.getByLabelText('New password'))
    await user.clear(screen.getByLabelText('Confirm new password'))
    await user.type(screen.getByLabelText('New password'), 'short')
    await user.type(screen.getByLabelText('Confirm new password'), 'short')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('at least 12 characters')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows "Current password is incorrect" and, crucially, keeps you signed in', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...base,
      'POST /api/auth/change-password': () => json(400, { detail: 'Current password is incorrect' }),
    })
    renderApp('/account')
    await fill(user, 'wrong-password-1', 'brand-new-password-1')

    expect(await screen.findByRole('alert')).toHaveTextContent('Current password is incorrect')
    expect(screen.getByRole('heading', { name: 'Account' })).toBeInTheDocument() // not bounced to login
    expect(screen.queryByLabelText('Email')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Current password')).toHaveValue('') // the rejected guess is not kept
  })

  it('explains rate limiting', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base, 'POST /api/auth/change-password': () => json(429, { detail: 'x' }, { 'Retry-After': '900' }) })
    renderApp('/account')
    await fill(user, 'wrong-password-1', 'brand-new-password-1')
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many failed attempts')
  })

  it('sends you to the login form if the session has expired meanwhile', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base, 'POST /api/auth/change-password': () => json(401, { detail: 'Not authenticated' }) })
    renderApp('/account')
    await fill(user, 'old-password-123', 'brand-new-password-1')
    expect(await screen.findByLabelText('Email')).toBeInTheDocument()
  })
})

describe('firm settings', () => {
  const settings = (days = 7) => ({ name: 'Demo & Associates', timezone: 'Asia/Kolkata', due_soon_days: days })

  it('shows the firm’s timezone and the window, and lets an admin change it with a minimal PATCH', async () => {
    const user = userEvent.setup()
    let days = 7
    const { calls } = mockFetch({
      ...base,
      'GET /api/firm/settings': () => json(200, settings(days)),
      'PATCH /api/firm/settings': (call) => {
        days = (call.body as { due_soon_days: number }).due_soon_days
        return json(200, settings(days))
      },
    })
    renderApp('/account')
    expect(await screen.findByText('Asia/Kolkata')).toBeInTheDocument()
    const input = screen.getByLabelText('“Due soon” window (days)')
    expect(input).toHaveValue(7)

    await user.clear(input)
    await user.type(input, '14')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))

    expect(await screen.findByText(/Task statuses now use the new window/)).toBeInTheDocument()
    const patch = calls.find((c) => c.method === 'PATCH')!
    expect(patch.body).toEqual({ due_soon_days: 14 })
    expect(patch.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(screen.getByLabelText('“Due soon” window (days)')).toHaveValue(14)
  })

  it('refuses out-of-range values in the browser without a request, and does nothing for an unchanged value', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(base)
    renderApp('/account')
    const input = await screen.findByLabelText('“Due soon” window (days)')
    for (const bad of ['0', '91', '2.5']) {
      await user.clear(input)
      await user.type(input, bad)
      fireEvent.submit(input.closest('form')!) // skips the browser's own min/max check to reach ours
      expect(await screen.findByText('Enter a whole number of days from 1 to 90.')).toBeInTheDocument()
    }
    await user.clear(input)
    await user.type(input, '7')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByText('No changes to save.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('shows the server’s message when saving fails', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base, 'PATCH /api/firm/settings': () => json(403, { detail: 'Administrator access required' }) })
    renderApp('/account')
    const input = await screen.findByLabelText('“Due soon” window (days)')
    await user.clear(input)
    await user.type(input, '10')
    await user.click(screen.getByRole('button', { name: 'Save settings' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Administrator access required')
  })

  it('is read-only for staff, with no save button', async () => {
    mockFetch({ ...base, 'GET /api/auth/me': () => json(200, STAFF_SESSION) })
    renderApp('/account')
    const input = await screen.findByLabelText('“Due soon” window (days)')
    expect(input).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save settings' })).not.toBeInTheDocument()
    expect(screen.getByText(/Only administrators can change it/)).toBeInTheDocument()
  })
})
