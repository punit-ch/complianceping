import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Task, TaskStatus } from '../lib/types'
import { SESSION, STAFF_SESSION, json, makeSummary, makeTask, makeType, makeUser, mockFetch } from '../test/mockFetch'
import { renderApp } from '../test/render'

const USERS = [makeUser({ id: 'u1', full_name: 'Asha Admin', role: 'admin' }), makeUser({ id: 'u2', full_name: 'Sam Staff' }), makeUser({ id: 'u3', full_name: 'Gone Guy', is_active: false })]
const TYPES = [makeType({ id: 't1', name: 'Monthly Filing' }), makeType({ id: 't2', name: 'Annual Return', frequency: 'annual' })]

const T_OVERDUE = makeTask({ id: 'k1', client_name: 'Alpha Pvt Ltd', status: 'overdue', days_until_due: -5 })
const T_TODAY = makeTask({ id: 'k2', client_name: 'Beta LLP', status: 'due_soon', days_until_due: 0, effective_due_date: '2026-11-10', scheduled_due_date: '2026-11-10', period_label: 'November 2026' })
const T_LATER = makeTask({ id: 'k3', client_name: 'Gamma Co', status: 'upcoming', days_until_due: 3, effective_due_date: '2026-11-13', scheduled_due_date: '2026-11-13', period_label: 'December 2026' })
const T_DONE = makeTask({ id: 'k4', client_name: 'Delta Co', status: 'completed', days_until_due: -9, completed_at: '2026-11-01T00:00:00Z', period_label: 'September 2026' })

const base = (session = SESSION) => ({
  'GET /api/auth/me': () => json(200, session),
  'GET /api/users': () => json(200, USERS),
  'GET /api/compliance-types': () => json(200, TYPES),
})

/** An in-memory server: the list, the counts and the actions stay consistent with each other. */
function taskServer(initial: Task[] = [T_OVERDUE, T_TODAY, T_LATER, T_DONE], session = SESSION) {
  const tasks = initial.map((t) => ({ ...t }))
  const matches = (t: Task, status: string) => (status === 'all' ? true : status === 'open' ? t.status !== 'completed' : t.status === status)
  const set = (id: string, patch: Partial<Task>) => { Object.assign(tasks.find((t) => t.id === id)!, patch); return tasks.find((t) => t.id === id)! }
  const routes = {
    ...base(session),
    'GET /api/compliance-tasks': (call: { path: string }) => {
      const q = new URL(call.path, 'http://x').searchParams
      const items = tasks.filter((t) => matches(t, q.get('status') ?? 'open'))
      return json(200, { items, total: items.length, page: Number(q.get('page') ?? 1), page_size: Number(q.get('page_size') ?? 25) })
    },
    'GET /api/compliance-tasks/summary': () => {
      const n = (s: TaskStatus) => tasks.filter((t) => t.status === s).length
      return json(200, makeSummary({ overdue: n('overdue'), due_soon: n('due_soon'), upcoming: n('upcoming'), completed: n('completed') }))
    },
    'POST /api/compliance-tasks/k1/complete': () => json(200, set('k1', { status: 'completed', completed_at: '2026-11-10T06:00:00Z' })),
    'POST /api/compliance-tasks/k4/reopen': () => json(200, set('k4', { status: 'overdue', completed_at: null })),
    'PUT /api/compliance-tasks/k1/due-date-override': (call: { body: unknown }) => {
      const b = call.body as { due_date: string; reason: string }
      return json(200, set('k1', { due_date_override: b.due_date, override_reason: b.reason, effective_due_date: b.due_date, status: 'upcoming', days_until_due: 20 }))
    },
    'DELETE /api/compliance-tasks/k3/due-date-override': () => json(200, set('k3', { due_date_override: null, override_reason: null })),
  }
  return { tasks, routes }
}

const taskCalls = (calls: { method: string; path: string }[]) => calls.filter((c) => c.method === 'GET' && /^\/api\/compliance-tasks\?/.test(c.path))
const params = (path: string) => new URL(path, 'http://x').searchParams

describe('tasks list', () => {
  it('shows each task with its client, period, due date, status and how far off it is', async () => {
    mockFetch(taskServer().routes)
    renderApp('/tasks?status=all')
    const overdueRow = (await screen.findByRole('link', { name: 'Alpha Pvt Ltd' })).closest('tr')!
    expect(within(overdueRow).getByText('Monthly Filing')).toBeInTheDocument()
    expect(within(overdueRow).getByText('October 2026')).toBeInTheDocument()
    expect(within(overdueRow).getByText('5 Nov 2026')).toBeInTheDocument()
    expect(within(overdueRow).getByText('Overdue')).toBeInTheDocument()
    expect(within(overdueRow).getByText('5 days overdue')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Alpha Pvt Ltd' })).toHaveAttribute('href', '/clients/c1')
    expect(within(screen.getByText('Beta LLP').closest('tr')!).getByText('Due today')).toBeInTheDocument()
    expect(within(screen.getByText('Gamma Co').closest('tr')!).getByText('in 3 days')).toBeInTheDocument()
    expect(within(screen.getByText('Delta Co').closest('tr')!).getAllByText('Completed')).toHaveLength(2) // badge + detail line
  })

  it('shows an overridden date with the original date and the recorded reason', async () => {
    const t = makeTask({ id: 'k9', due_date_override: '2026-12-15', override_reason: 'Client abroad until December', effective_due_date: '2026-12-15', status: 'upcoming', days_until_due: 35 })
    mockFetch(taskServer([t]).routes)
    renderApp('/tasks')
    expect(await screen.findByText('15 Dec 2026')).toBeInTheDocument()
    expect(screen.getByText(/Changed from 5 Nov 2026: Client abroad until December/)).toBeInTheDocument()
  })

  it('flags demo tasks', async () => {
    mockFetch(taskServer([makeTask({ id: 'd', is_demo: true })]).routes)
    renderApp('/tasks')
    expect(await screen.findByText('Demo')).toBeInTheDocument()
  })

  it('asks for open work by default, first page, 25 per page', async () => {
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks')
    await screen.findByText('Alpha Pvt Ltd')
    const p = params(taskCalls(calls)[0]!.path)
    expect([p.get('status'), p.get('page'), p.get('page_size')]).toEqual(['open', '1', '25'])
    expect(screen.queryByText('Delta Co')).not.toBeInTheDocument() // completed work is not "open"
  })

  it('has a Tasks link in the navigation for everyone', async () => {
    mockFetch(taskServer([], STAFF_SESSION).routes)
    renderApp('/clients')
    expect(await screen.findByRole('link', { name: 'Tasks' })).toHaveAttribute('href', '/tasks')
  })
})

describe('status chips and the URL', () => {
  it('shows counts from the summary and the firm’s "today" and window', async () => {
    mockFetch(taskServer().routes)
    renderApp('/tasks')
    expect(await screen.findByRole('button', { name: /^Overdue 1$/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Due soon 1$/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Upcoming 1$/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Completed 1$/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Open 3$/ })).toHaveAttribute('aria-pressed', 'true') // overdue + due soon + upcoming
    expect(screen.getByText(/As of 10 Nov 2026 · “due soon” means the next 7 days/)).toBeInTheDocument()
  })

  it('clicking a chip filters the list and highlights it', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks')
    await screen.findByText('Alpha Pvt Ltd')
    await user.click(screen.getByRole('button', { name: /^Overdue/ }))
    await waitFor(() => expect(params(taskCalls(calls).at(-1)!.path).get('status')).toBe('overdue'))
    expect(screen.getByRole('button', { name: /^Overdue/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /^Open/ })).toHaveAttribute('aria-pressed', 'false')
    expect(await screen.findByText('Alpha Pvt Ltd')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText('Beta LLP')).not.toBeInTheDocument())
  })

  it('opens straight onto a filtered list from a link (status, type and page come from the URL)', async () => {
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks?status=overdue&type=t2&assignee=u2&page=2')
    await screen.findByRole('group', { name: 'Filter by status' })
    await waitFor(() => expect(taskCalls(calls).length).toBeGreaterThan(0))
    const p = params(taskCalls(calls)[0]!.path)
    expect([p.get('status'), p.get('compliance_type_id'), p.get('assigned_user_id'), p.get('page')]).toEqual(['overdue', 't2', 'u2', '2'])
    expect(screen.getByRole('button', { name: /^Overdue/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByLabelText('Compliance type')).toHaveValue('t2')
  })

  it('ignores nonsense in the URL instead of breaking', async () => {
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks?status=weird&page=abc')
    await screen.findByText('Alpha Pvt Ltd')
    const p = params(taskCalls(calls)[0]!.path)
    expect([p.get('status'), p.get('page')]).toEqual(['open', '1'])
  })

  it('passes the filters to the summary too, so the chip counts describe the same slice of work', async () => {
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks?type=t1&assignee=u2&status=overdue')
    await screen.findByRole('button', { name: /^Overdue/ })
    const summaryCall = calls.find((c) => c.path.startsWith('/api/compliance-tasks/summary'))!
    expect([params(summaryCall.path).get('compliance_type_id'), params(summaryCall.path).get('assigned_user_id')]).toEqual(['t1', 'u2'])
    expect(params(summaryCall.path).has('status')).toBe(false) // counts per status never depend on the status filter
  })
})

describe('filters and paging', () => {
  it('offers active types and active team members only, and sends the choices', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks')
    const assignee = await screen.findByLabelText('Client assigned to')
    await waitFor(() => expect(within(assignee).getAllByRole('option').map((o) => o.textContent)).toEqual(['Anyone', 'Asha Admin', 'Sam Staff']))
    await user.selectOptions(screen.getByLabelText('Compliance type'), 't2')
    await user.selectOptions(assignee, 'u2')
    await waitFor(() => {
      const p = params(taskCalls(calls).at(-1)!.path)
      expect([p.get('compliance_type_id'), p.get('assigned_user_id')]).toEqual(['t2', 'u2'])
    })
  })

  it('paginates through the URL and goes back to page 1 when a filter changes', async () => {
    const user = userEvent.setup()
    const many = Array.from({ length: 60 }, (_, i) => makeTask({ id: `m${i}`, client_name: `Client ${i}` }))
    const calls = mockFetch({
      ...base(),
      'GET /api/compliance-tasks': (call) => {
        const q = params(call.path); const page = Number(q.get('page')); const size = Number(q.get('page_size'))
        return json(200, { items: many.slice((page - 1) * size, page * size), total: 60, page, page_size: size })
      },
      'GET /api/compliance-tasks/summary': () => json(200, makeSummary()),
    }).calls
    renderApp('/tasks')
    expect(await screen.findByText(/60 tasks · page 1 of 3/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText(/page 2 of 3/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText(/page 3 of 3/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: /^Overdue/ }))
    await waitFor(() => expect(params(taskCalls(calls).at(-1)!.path).get('page')).toBe('1')) // never "page 3 of the new filter"
  })

  it('handles a page that no longer exists (e.g. after completing the last task on it) by offering the first page', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...base(),
      'GET /api/compliance-tasks': () => json(200, { items: [], total: 3, page: 5, page_size: 25 }),
      'GET /api/compliance-tasks/summary': () => json(200, makeSummary()),
    })
    renderApp('/tasks?page=5')
    expect(await screen.findByText('There are no tasks on this page.')).toBeInTheDocument()
    expect(params(taskCalls(calls).at(-1)!.path).get('page')).toBe('5')
    await user.click(screen.getByRole('button', { name: 'Back to the first page' }))
    await waitFor(() => expect(params(taskCalls(calls).at(-1)!.path).get('page')).toBe('1')) // the page parameter was dropped
  })
})

describe('empty and error states', () => {
  const emptyRoutes = (total = 0) => ({
    ...base(),
    'GET /api/compliance-tasks': () => json(200, { items: [], total, page: 1, page_size: 25 }),
    'GET /api/compliance-tasks/summary': () => json(200, makeSummary({ overdue: 0, due_soon: 0, upcoming: 0, completed: 0 })),
  })

  it('points a brand-new firm to where tasks come from', async () => {
    mockFetch(emptyRoutes())
    renderApp('/tasks')
    expect(await screen.findByText(/Nothing open/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Compliance types' })).toHaveAttribute('href', '/compliance')
  })

  it('says "no tasks match" when filters are active', async () => {
    mockFetch(emptyRoutes())
    renderApp('/tasks?status=overdue')
    expect(await screen.findByText('No tasks match these filters.')).toBeInTheDocument()
  })

  it('offers a retry when loading fails', async () => {
    const user = userEvent.setup()
    let fail = true
    const s = taskServer()
    mockFetch({ ...s.routes, 'GET /api/compliance-tasks': (c) => (fail ? json(500, { detail: 'boom' }) : s.routes['GET /api/compliance-tasks'](c)) })
    renderApp('/tasks')
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Alpha Pvt Ltd')).toBeInTheDocument()
  })

  it('ignores a slow earlier response that arrives after a newer one', async () => {
    const user = userEvent.setup()
    let releaseOverdue: (r: Response) => void = () => undefined
    const s = taskServer()
    mockFetch({
      ...s.routes,
      'GET /api/compliance-tasks': (call) => {
        const status = params(call.path).get('status')
        if (status === 'overdue') return new Promise<Response>((resolve) => (releaseOverdue = resolve))
        return s.routes['GET /api/compliance-tasks'](call)
      },
    })
    renderApp('/tasks')
    await screen.findByText('Alpha Pvt Ltd')
    await user.click(screen.getByRole('button', { name: /^Overdue/ })) // slow
    await user.click(screen.getByRole('button', { name: /^Completed/ })) // fast, and the one the user wants
    expect(await screen.findByText('Delta Co')).toBeInTheDocument()
    releaseOverdue(json(200, { items: [T_OVERDUE], total: 1, page: 1, page_size: 25 }))
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.getByText('Delta Co')).toBeInTheDocument()
    expect(screen.queryByText('Alpha Pvt Ltd')).not.toBeInTheDocument()
  })
})

describe('completing, reopening and changing due dates', () => {
  it('completes a task: POST with the CSRF token, a confirmation, and both the list and the counts refresh', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks')
    await user.click(await screen.findByRole('button', { name: 'Complete Alpha Pvt Ltd October 2026' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Completed Alpha Pvt Ltd October 2026.')
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.path).toBe('/api/compliance-tasks/k1/complete')
    expect(post.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    await waitFor(() => expect(screen.queryByText('Alpha Pvt Ltd')).not.toBeInTheDocument()) // no longer open work
    expect(await screen.findByRole('button', { name: /^Overdue 0$/ })).toBeInTheDocument() // counts refreshed too
    expect(await screen.findByRole('button', { name: /^Completed 2$/ })).toBeInTheDocument()
  })

  it('reopens a completed task', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks?status=completed')
    await user.click(await screen.findByRole('button', { name: 'Reopen Delta Co September 2026' }))
    expect(await screen.findByText('Reopened Delta Co September 2026.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.path === '/api/compliance-tasks/k4/reopen')).toBe(true)
  })

  it('changes a due date with a reason: shows the form, sends date and reason, then shows the change', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks?status=all')
    await user.click(await screen.findByRole('button', { name: 'Change due date for Alpha Pvt Ltd October 2026' }))
    expect(screen.getByLabelText('New due date')).toHaveValue('2026-11-05') // starts from the current date
    fireEvent.change(screen.getByLabelText('New due date'), { target: { value: '2026-12-15' } })
    await user.type(screen.getByLabelText(/^Reason/), '  Extension granted by the department ')
    await user.click(screen.getByRole('button', { name: 'Save date' }))

    expect(await screen.findByText('Due date changed for Alpha Pvt Ltd October 2026.')).toBeInTheDocument()
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.body).toEqual({ due_date: '2026-12-15', reason: 'Extension granted by the department' })
    expect(put.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(await screen.findByText(/Changed from 5 Nov 2026: Extension granted by the department/)).toBeInTheDocument()
    expect(screen.queryByLabelText('New due date')).not.toBeInTheDocument() // the editor closed
  })

  it('cancelling the date editor sends nothing', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer().routes)
    renderApp('/tasks')
    await user.click(await screen.findByRole('button', { name: /Change due date for Alpha/ }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByLabelText('New due date')).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
  })

  it('restores the scheduled date of an overridden task', async () => {
    const user = userEvent.setup()
    const overridden = makeTask({ id: 'k3', client_name: 'Gamma Co', due_date_override: '2026-12-01', override_reason: 'moved', effective_due_date: '2026-12-01', status: 'upcoming', days_until_due: 21, period_label: 'December 2026' })
    const { calls } = mockFetch(taskServer([overridden]).routes)
    renderApp('/tasks')
    await user.click(await screen.findByRole('button', { name: 'Restore scheduled date for Gamma Co December 2026' }))
    expect(await screen.findByText('Scheduled date restored for Gamma Co December 2026.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/api/compliance-tasks/k3/due-date-override')).toBe(true)
  })

  it('offers "Restore date" only when a task has an override, and completed tasks only offer Reopen', async () => {
    mockFetch(taskServer().routes)
    renderApp('/tasks?status=all')
    await screen.findByText('Alpha Pvt Ltd')
    expect(screen.queryByRole('button', { name: /Restore scheduled date/ })).not.toBeInTheDocument()
    const doneRow = screen.getByText('Delta Co').closest('tr')!
    expect(within(doneRow).getByRole('button', { name: /Reopen/ })).toBeInTheDocument()
    expect(within(doneRow).queryByRole('button', { name: /Complete|Change due date/ })).not.toBeInTheDocument()
  })

  it('shows the server’s reason when an action is refused, and still refreshes', async () => {
    const user = userEvent.setup()
    const s = taskServer()
    const { calls } = mockFetch({
      ...s.routes,
      'PUT /api/compliance-tasks/k1/due-date-override': () => json(422, { detail: [{ msg: 'String should have at least 3 characters' }] }),
    })
    renderApp('/tasks')
    await user.click(await screen.findByRole('button', { name: /Change due date for Alpha/ }))
    await user.type(screen.getByLabelText(/^Reason/), 'abc')
    await user.click(screen.getByRole('button', { name: 'Save date' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('at least 3 characters')
    expect(calls.filter(c => c.path.startsWith('/api/compliance-tasks?')).length).toBeGreaterThan(1) // reloaded after the failure too
  })

  it('shows a conflict message (e.g. the task was completed elsewhere)', async () => {
    const user = userEvent.setup()
    const s = taskServer()
    mockFetch({ ...s.routes, 'POST /api/compliance-tasks/k1/complete': () => json(404, { detail: 'Task not found' }) })
    renderApp('/tasks')
    await user.click(await screen.findByRole('button', { name: /Complete Alpha/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Task not found')
  })

  it('works the same for staff', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(taskServer(undefined, STAFF_SESSION).routes)
    renderApp('/tasks')
    await user.click(await screen.findByRole('button', { name: /Complete Alpha/ }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
  })
})
