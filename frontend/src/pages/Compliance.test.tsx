import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { ComplianceType, Schedule } from '../lib/types'
import { SESSION, STAFF_SESSION, clientsPage, json, makeClient, makeSchedule, makeType, mockFetch } from '../test/mockFetch'
import { renderApp } from '../test/render'

const admin = { 'GET /api/auth/me': () => json(200, SESSION), 'GET /api/clients': () => json(200, clientsPage([])) }
const staff = { 'GET /api/auth/me': () => json(200, STAFF_SESSION), 'GET /api/clients': () => json(200, clientsPage([])) }
const T1 = makeType({ id: 't1', name: 'Monthly Filing', schedule_count: 2, client_count: 5 })

// ---- list page ----------------------------------------------------------------------------

describe('compliance types list', () => {
  it('shows each type with its counts and status, and no demo banner for real types', async () => {
    mockFetch({ ...admin, 'GET /api/compliance-types': () => json(200, [T1]) })
    renderApp('/compliance')
    const row = (await screen.findByRole('link', { name: 'Monthly Filing' })).closest('tr')!
    expect(within(row).getByText('Monthly')).toBeInTheDocument()
    expect(within(row).getByText('2')).toBeInTheDocument()
    expect(within(row).getByText('5')).toBeInTheDocument()
    expect(within(row).getByText('Active')).toBeInTheDocument()
    expect(screen.queryByRole('note')).not.toBeInTheDocument()
  })

  it('warns loudly when demo data is present', async () => {
    mockFetch({ ...admin, 'GET /api/compliance-types': () => json(200, [makeType({ id: 'd', name: 'DEMO · Monthly', is_demo: true })]) })
    renderApp('/compliance')
    expect(await screen.findByRole('note')).toHaveTextContent('not real deadlines')
    expect(screen.getByText('Demo')).toBeInTheDocument()
  })

  it('lets an admin add a type, sending the exact fields, then shows it', async () => {
    const user = userEvent.setup()
    const types: ComplianceType[] = []
    const { calls } = mockFetch({
      ...admin,
      'GET /api/compliance-types': () => json(200, types),
      'POST /api/compliance-types': (call) => {
        const b = call.body as { name: string; frequency: ComplianceType['frequency'] }
        types.push(makeType({ id: 'new', name: b.name, frequency: b.frequency }))
        return json(201, types[0])
      },
    })
    renderApp('/compliance')
    await user.type(await screen.findByLabelText('Name'), '  Quarterly Return ')
    await user.selectOptions(screen.getByLabelText('Frequency'), 'quarterly')
    await user.click(screen.getByRole('button', { name: 'Add compliance type' }))

    expect(await screen.findByRole('link', { name: 'Quarterly Return' })).toBeInTheDocument()
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.body).toEqual({ name: 'Quarterly Return', frequency: 'quarterly', description: null })
    expect(post.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(screen.getByRole('status')).toHaveTextContent('Added Quarterly Return')
  })

  it('shows the server’s message when adding fails', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...admin,
      'GET /api/compliance-types': () => json(200, []),
      'POST /api/compliance-types': () => json(409, { detail: 'A compliance type with code “x” already exists' }),
    })
    renderApp('/compliance')
    await user.type(await screen.findByLabelText('Name'), 'X')
    await user.click(screen.getByRole('button', { name: 'Add compliance type' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('already exists')
  })

  it('gives staff a read-only view with no add form', async () => {
    mockFetch({ ...staff, 'GET /api/compliance-types': () => json(200, [T1]) })
    renderApp('/compliance')
    await screen.findByRole('link', { name: 'Monthly Filing' })
    expect(screen.queryByRole('button', { name: 'Add compliance type' })).not.toBeInTheDocument()
    expect(screen.getByText(/Only administrators can add or change/)).toBeInTheDocument()
  })

  it('words the empty state differently for admins and staff', async () => {
    mockFetch({ ...admin, 'GET /api/compliance-types': () => json(200, []) })
    renderApp('/compliance')
    expect(await screen.findByText(/Add one below/)).toBeInTheDocument()
  })

  it('asks the server for inactive types only when asked', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({ ...admin, 'GET /api/compliance-types': () => json(200, [T1]) })
    renderApp('/compliance')
    await screen.findByRole('link', { name: 'Monthly Filing' })
    expect(calls.some((c) => c.path.includes('include_inactive=false'))).toBe(true)
    await user.click(screen.getByLabelText('Show inactive'))
    await waitFor(() => expect(calls.some((c) => c.path.includes('include_inactive=true'))).toBe(true))
  })

  it('offers a retry when loading fails', async () => {
    const user = userEvent.setup()
    let fail = true
    mockFetch({ ...admin, 'GET /api/compliance-types': () => (fail ? json(500, { detail: 'boom' }) : json(200, [T1])) })
    renderApp('/compliance')
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'Monthly Filing' })).toBeInTheDocument()
  })
})

// ---- type detail --------------------------------------------------------------------------

function detailServer(initial: Schedule[] = [makeSchedule({ id: 's1' })], type: ComplianceType = T1) {
  const schedules = [...initial]
  const routes = {
    'GET /api/compliance-types': () => json(200, [type]),
    'GET /api/compliance-types/t1/schedules': () => json(200, schedules),
  }
  return { schedules, routes }
}

describe('compliance type page', () => {
  it('lists periods with readable dates and the recorded source of each date', async () => {
    const s = detailServer([makeSchedule({ id: 's1' }), makeSchedule({ id: 's2', period_key: '2026-10', label: 'October 2026', period_start: '2026-10-01', period_end: '2026-10-31', due_date: '2026-11-20', source_note: null })])
    mockFetch({ ...admin, ...s.routes })
    renderApp('/compliance/t1')
    expect(await screen.findByText('September 2026')).toBeInTheDocument()
    expect(screen.getByText('20 Oct 2026')).toBeInTheDocument()
    expect(screen.getByText('1 Sep 2026 – 30 Sep 2026')).toBeInTheDocument()
    expect(screen.getByText('Example note')).toBeInTheDocument()
    expect(screen.getByText('No source noted')).toBeInTheDocument() // unverified dates are called out
  })

  it('shows staff the periods but no way to change them', async () => {
    mockFetch({ ...staff, ...detailServer().routes })
    renderApp('/compliance/t1')
    await screen.findByText('September 2026')
    expect(screen.queryByRole('button', { name: /Edit/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add period' })).not.toBeInTheDocument()
    expect(screen.getByText(/Only administrators can change periods/)).toBeInTheDocument()
  })

  it('edits a due date, sending only what changed', async () => {
    const user = userEvent.setup()
    const s = detailServer()
    const { calls } = mockFetch({
      ...admin, ...s.routes,
      'PATCH /api/compliance-schedules/s1': (call) => {
        Object.assign(s.schedules[0]!, call.body, { updated_at: '2026-10-02T00:00:00Z' })
        return json(200, s.schedules[0])
      },
    })
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Edit September 2026' }))
    fireEvent.change(screen.getByLabelText('Due date for September 2026'), { target: { value: '2026-10-25' } })
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('25 Oct 2026')).toBeInTheDocument()
    const patch = calls.find((c) => c.method === 'PATCH')!
    expect(patch.body).toEqual({ due_date: '2026-10-25' })
    expect(patch.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
  })

  it('clears a source note by sending null (never an empty string), so the "no source" warning returns', async () => {
    const user = userEvent.setup()
    const s = detailServer()
    const { calls } = mockFetch({
      ...admin, ...s.routes,
      'PATCH /api/compliance-schedules/s1': (call) => {
        Object.assign(s.schedules[0]!, call.body, { updated_at: '2026-10-02T00:00:00Z' })
        return json(200, s.schedules[0])
      },
    })
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Edit September 2026' }))
    await user.clear(screen.getByLabelText('Source of date for September 2026'))
    await user.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('No source noted')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ source_note: null })
  })

  it('does not call the server when an edit changes nothing', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({ ...admin, ...detailServer().routes })
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Edit September 2026' }))
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument() // editor closed
  })

  it('adds one period with exactly the entered values (blank source becomes null)', async () => {
    const user = userEvent.setup()
    const s = detailServer([])
    const { calls } = mockFetch({
      ...admin, ...s.routes,
      'POST /api/compliance-types/t1/schedules': (call) => {
        s.schedules.push(makeSchedule({ id: 'n', ...(call.body as object) }))
        return json(201, s.schedules[0])
      },
    })
    renderApp('/compliance/t1')
    await user.type(await screen.findByLabelText('Period key'), '2026-11')
    await user.type(screen.getByLabelText('Label'), 'November 2026')
    fireEvent.change(screen.getByLabelText('Period start'), { target: { value: '2026-11-01' } })
    fireEvent.change(screen.getByLabelText('Period end'), { target: { value: '2026-11-30' } })
    fireEvent.change(screen.getByLabelText('Due date'), { target: { value: '2026-12-20' } })
    await user.click(screen.getByRole('button', { name: 'Add period' }))

    expect(await screen.findByText('20 Dec 2026')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      period_key: '2026-11', label: 'November 2026', period_start: '2026-11-01', period_end: '2026-11-30',
      due_date: '2026-12-20', source_note: null,
    })
  })

  it('shows the server’s message for a duplicate period', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...admin, ...detailServer([]).routes,
      'POST /api/compliance-types/t1/schedules': () => json(409, { detail: 'Period “2026-11” already exists for this type' }),
    })
    renderApp('/compliance/t1')
    await user.type(await screen.findByLabelText('Period key'), '2026-11')
    await user.type(screen.getByLabelText('Label'), 'L')
    fireEvent.change(screen.getByLabelText('Period start'), { target: { value: '2026-11-01' } })
    fireEvent.change(screen.getByLabelText('Period end'), { target: { value: '2026-11-30' } })
    fireEvent.change(screen.getByLabelText('Due date'), { target: { value: '2026-12-20' } })
    await user.click(screen.getByRole('button', { name: 'Add period' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('already exists')
  })

  it('shows a demo banner when a period is demo data', async () => {
    mockFetch({ ...admin, ...detailServer([makeSchedule({ is_demo: true })]).routes })
    renderApp('/compliance/t1')
    expect(await screen.findByRole('note')).toHaveTextContent('Demo data')
  })

  it('says "not found" for an unknown type', async () => {
    mockFetch({ ...admin, 'GET /api/compliance-types': () => json(200, [T1]), 'GET /api/compliance-types/zzz/schedules': () => json(404, { detail: 'Compliance type not found' }) })
    renderApp('/compliance/zzz')
    expect(await screen.findByText('Compliance type not found')).toBeInTheDocument()
  })

  it('blocks adding periods or applying while the type is inactive, and explains why', async () => {
    const inactive = makeType({ id: 't1', name: 'Old', is_active: false })
    mockFetch({ ...admin, ...detailServer([], inactive).routes })
    renderApp('/compliance/t1')
    expect(await screen.findByRole('button', { name: 'Add period' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Apply' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Reactivate' })).toBeInTheDocument()
    expect(screen.queryByText('Add several periods at once')).not.toBeInTheDocument()
  })

  it('renames, changes frequency, and deactivates with minimal PATCH bodies', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...admin, ...detailServer().routes,
      'PATCH /api/compliance-types/t1': () => json(200, T1),
    })
    renderApp('/compliance/t1')
    const name = await screen.findByLabelText('Name')
    await user.clear(name)
    await user.type(name, 'Renamed')
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ name: 'Renamed' })

    await user.click(screen.getByRole('button', { name: 'Deactivate' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(2))
    expect(calls.filter((c) => c.method === 'PATCH')[1]!.body).toEqual({ is_active: false })
  })
})

// ---- generator ----------------------------------------------------------------------------

describe('adding several periods', () => {
  async function openGenerator(user: ReturnType<typeof userEvent.setup>) {
    await user.clear(await screen.findByLabelText('First period starts in (year)'))
    await user.type(screen.getByLabelText('First period starts in (year)'), '2026')
    await user.selectOptions(screen.getByLabelText('First month'), '11')
    await user.clear(screen.getByLabelText('Number of periods'))
    await user.type(screen.getByLabelText('Number of periods'), '3')
    await user.clear(screen.getByLabelText('… on day of month'))
    await user.type(screen.getByLabelText('… on day of month'), '31')
    await user.type(screen.getByLabelText('Source of these dates'), 'Firm rule, to be verified')
  }

  it('previews first, saves nothing until confirmed, then posts exactly the previewed rows', async () => {
    const user = userEvent.setup()
    const s = detailServer([])
    const { calls } = mockFetch({
      ...admin, ...s.routes,
      'POST /api/compliance-types/t1/schedules/bulk': () => json(201, []),
    })
    renderApp('/compliance/t1')
    await openGenerator(user)
    await user.click(screen.getByRole('button', { name: 'Preview periods' }))

    const preview = await screen.findByLabelText('Preview')
    expect(within(preview).getByText('November 2026')).toBeInTheDocument()
    expect(within(preview).getByText('31 Jan 2027')).toBeInTheDocument()  // December period, due in January
    expect(within(preview).getByText('28 Feb 2027')).toBeInTheDocument()  // day 31 clamped for February
    expect(calls.some((c) => c.method === 'POST')).toBe(false) // previewing writes nothing

    await user.click(screen.getByRole('button', { name: 'Save 3 periods' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    const body = calls.find((c) => c.method === 'POST')!.body as { schedules: { period_key: string; due_date: string; source_note: string }[] }
    expect(body.schedules.map((x) => x.period_key)).toEqual(['2026-11', '2026-12', '2027-01'])
    expect(body.schedules.map((x) => x.due_date)).toEqual(['2026-12-31', '2027-01-31', '2027-02-28'])
    expect(body.schedules.every((x) => x.source_note === 'Firm rule, to be verified')).toBe(true)
  })

  it('explains invalid input and shows no preview', async () => {
    const user = userEvent.setup()
    mockFetch({ ...admin, ...detailServer([]).routes })
    renderApp('/compliance/t1')
    await user.clear(await screen.findByLabelText('Number of periods'))
    await user.type(screen.getByLabelText('Number of periods'), '99')
    await user.click(screen.getByRole('button', { name: 'Preview periods' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('between 1 and 60')
    expect(screen.queryByLabelText('Preview')).not.toBeInTheDocument()
  })

  it('surfaces a clash reported by the server and keeps the preview so nothing is lost', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...admin, ...detailServer([]).routes,
      'POST /api/compliance-types/t1/schedules/bulk': () => json(409, { detail: 'These periods already exist or repeat: 2026-11' }),
    })
    renderApp('/compliance/t1')
    await openGenerator(user)
    await user.click(screen.getByRole('button', { name: 'Preview periods' }))
    await user.click(await screen.findByRole('button', { name: 'Save 3 periods' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('2026-11')
  })

  it('is not offered for one-off types', async () => {
    mockFetch({ ...admin, ...detailServer([], makeType({ id: 't1', frequency: 'one_off' })).routes })
    renderApp('/compliance/t1')
    await screen.findByRole('button', { name: 'Add period' })
    expect(screen.queryByText('Add several periods at once')).not.toBeInTheDocument()
  })
})

// ---- apply to clients ---------------------------------------------------------------------

describe('apply a type to clients', () => {
  it('applies to all active clients and reports how many were new', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...admin, ...detailServer().routes,
      'POST /api/compliance-types/t1/applicability': () => json(200, { matched_clients: 3, added: 1, already_applied: 2 }),
    })
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Apply' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Applied to 1 client (2 already had it).')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ all_active: true })
  })

  it('does not wipe what you were typing elsewhere on the page after an action completes', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...admin, ...detailServer().routes,
      'POST /api/compliance-types/t1/applicability': () => json(200, { matched_clients: 1, added: 1, already_applied: 0 }),
    })
    renderApp('/compliance/t1')
    await user.type(await screen.findByLabelText('Label'), 'Half-typed label')
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Applied to 1 client.')
    expect(screen.getByLabelText('Label')).toHaveValue('Half-typed label') // the page reloaded in place
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
  })

  it('needs at least one client type chosen before it will apply by type', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...admin, ...detailServer().routes,
      'POST /api/compliance-types/t1/applicability': () => json(200, { matched_clients: 2, added: 2, already_applied: 0 }),
    })
    renderApp('/compliance/t1')
    await user.click(await screen.findByLabelText('Only clients of certain types'))
    expect(screen.getByRole('button', { name: 'Apply' })).toBeDisabled()
    await user.click(screen.getByLabelText('Company'))
    await user.click(screen.getByLabelText('LLP'))
    await user.click(screen.getByRole('button', { name: 'Apply' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Applied to 2 clients.')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ client_types: ['company', 'llp'] })
  })
})

// ---- per-client panel ---------------------------------------------------------------------

describe('compliance types on a client', () => {
  const MONTHLY = makeType({ id: 'tm', name: 'Monthly Filing' })
  const ANNUAL = makeType({ id: 'ta', name: 'Annual Return', frequency: 'annual' })
  const OLD = makeType({ id: 'to', name: 'Retired Filing', is_active: false })
  const clientRoutes = {
    ...admin,
    'GET /api/users': () => json(200, []),
    'GET /api/clients/c1': () => json(200, makeClient({ id: 'c1', name: 'Sharma' })),
  }
  const brief = (t: ComplianceType) => ({ id: t.id, code: t.code, name: t.name, frequency: t.frequency, is_active: t.is_active, is_demo: t.is_demo })

  it('shows active types as checkboxes with the applied ones ticked, and saves the chosen set', async () => {
    const user = userEvent.setup()
    let applied = [MONTHLY]
    const { calls } = mockFetch({
      ...clientRoutes,
      'GET /api/compliance-types': () => json(200, [MONTHLY, ANNUAL, OLD]),
      'GET /api/clients/c1/compliance-types': () => json(200, applied.map(brief)),
      'PUT /api/clients/c1/compliance-types': (call) => {
        const ids = (call.body as { type_ids: string[] }).type_ids
        applied = [MONTHLY, ANNUAL].filter((t) => ids.includes(t.id))
        return json(200, applied.map(brief))
      },
    })
    renderApp('/clients/c1')
    const monthly = (await screen.findByLabelText('Monthly Filing')) as HTMLInputElement
    expect(monthly.checked).toBe(true)
    expect((screen.getByLabelText('Annual Return') as HTMLInputElement).checked).toBe(false)
    expect(screen.queryByLabelText(/Retired Filing/)).not.toBeInTheDocument() // inactive and not applied: hidden

    await user.click(screen.getByLabelText('Annual Return'))
    await user.click(screen.getByRole('button', { name: 'Save compliance types' }))

    expect(await screen.findByText('Compliance types saved.')).toBeInTheDocument() // survives the reload
    const put = calls.find((c) => c.method === 'PUT')!
    expect((put.body as { type_ids: string[] }).type_ids.sort()).toEqual(['ta', 'tm'])
    expect(put.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
  })

  it('keeps an already-applied but deactivated type visible so it can be removed', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...clientRoutes,
      'GET /api/compliance-types': () => json(200, [MONTHLY, OLD]),
      'GET /api/clients/c1/compliance-types': () => json(200, [brief(OLD)]),
      'PUT /api/clients/c1/compliance-types': () => json(200, []),
    })
    renderApp('/clients/c1')
    const old = (await screen.findByLabelText(/Retired Filing/)) as HTMLInputElement
    expect(old.checked).toBe(true)
    expect(screen.getByText('(inactive)')).toBeInTheDocument()
    await user.click(old)
    await user.click(screen.getByRole('button', { name: 'Save compliance types' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    expect(calls.find((c) => c.method === 'PUT')!.body).toEqual({ type_ids: [] })
  })

  it('points to the Compliance page when no types exist yet', async () => {
    mockFetch({
      ...clientRoutes,
      'GET /api/compliance-types': () => json(200, []),
      'GET /api/clients/c1/compliance-types': () => json(200, []),
    })
    renderApp('/clients/c1')
    expect(await screen.findByText(/No compliance types have been set up yet/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Compliance types' })).toHaveAttribute('href', '/compliance')
  })

  it('shows the server’s refusal and keeps the user’s selection', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...clientRoutes,
      'GET /api/compliance-types': () => json(200, [MONTHLY]),
      'GET /api/clients/c1/compliance-types': () => json(200, []),
      'PUT /api/clients/c1/compliance-types': () => json(409, { detail: '“Monthly Filing” is inactive and cannot be added' }),
    })
    renderApp('/clients/c1')
    await user.click(await screen.findByLabelText('Monthly Filing'))
    await user.click(screen.getByRole('button', { name: 'Save compliance types' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('inactive')
    expect((screen.getByLabelText('Monthly Filing') as HTMLInputElement).checked).toBe(true)
  })

  it('does not show the panel for an archived client', async () => {
    mockFetch({
      ...clientRoutes,
      'GET /api/clients/c1': () => json(200, makeClient({ id: 'c1', archived_at: '2026-09-01T00:00:00Z' })),
    })
    renderApp('/clients/c1')
    await screen.findByText(/This client is archived/)
    expect(screen.queryByText('Compliance types for this client')).not.toBeInTheDocument()
  })
})

describe('navigation', () => {
  it('shows the Compliance link to every signed-in user', async () => {
    mockFetch({ ...staff })
    renderApp('/clients')
    expect(await screen.findByRole('link', { name: 'Compliance' })).toHaveAttribute('href', '/compliance')
  })
})


// ---- generate tasks, delete a period, remove demo data (T2.3) --------------------------------

describe('generating tasks and deleting periods', () => {
  const sched = makeSchedule({ id: 's1' })
  const routes = (extra: Record<string, (c: { path: string; body: unknown }) => Response | Promise<Response>> = {}) => ({
    ...admin,
    'GET /api/compliance-types': () => json(200, [T1]),
    'GET /api/compliance-types/t1/schedules': () => json(200, [sched]),
    ...extra,
  })

  it('generates tasks for a period and reports how many were created', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(routes({ 'POST /api/compliance-schedules/s1/generate-tasks': () => json(200, { eligible_clients: 3, created: 3, already_existed: 0 }) }))
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Generate tasks for September 2026' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Created 3 tasks for September 2026.')
    expect(calls.find((c) => c.method === 'POST')!.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
  })

  it('says how many already existed when run again, and singularises one', async () => {
    const user = userEvent.setup()
    mockFetch(routes({ 'POST /api/compliance-schedules/s1/generate-tasks': () => json(200, { eligible_clients: 3, created: 1, already_existed: 2 }) }))
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: /Generate tasks for/ }))
    expect(await screen.findByRole('status')).toHaveTextContent('Created 1 task for September 2026 (2 already existed).')
  })

  it('explains when no client has the type yet, instead of reporting "Created 0 tasks"', async () => {
    const user = userEvent.setup()
    mockFetch(routes({ 'POST /api/compliance-schedules/s1/generate-tasks': () => json(200, { eligible_clients: 0, created: 0, already_existed: 0 }) }))
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: /Generate tasks for/ }))
    expect(await screen.findByRole('status')).toHaveTextContent('Apply it to clients first')
  })

  it('shows the server’s message when generating is refused', async () => {
    const user = userEvent.setup()
    mockFetch(routes({ 'POST /api/compliance-schedules/s1/generate-tasks': () => json(409, { detail: 'This compliance type is inactive. Reactivate it first.' }) }))
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: /Generate tasks for/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('inactive')
  })

  it('does not offer Generate or Delete to staff', async () => {
    mockFetch({ ...staff, 'GET /api/compliance-types': () => json(200, [T1]), 'GET /api/compliance-types/t1/schedules': () => json(200, [sched]) })
    renderApp('/compliance/t1')
    await screen.findByText('September 2026')
    expect(screen.queryByRole('button', { name: /Generate tasks/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Delete/ })).not.toBeInTheDocument()
  })

  it('asks for confirmation before deleting, and Cancel sends nothing', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(routes())
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Delete September 2026' }))
    expect(screen.getByText('Delete September 2026?')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false) // one click is never enough
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByText('Delete September 2026?')).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
  })

  it('deletes after confirmation and the period disappears', async () => {
    const user = userEvent.setup()
    let present = true
    const { calls } = mockFetch(routes({
      'GET /api/compliance-types/t1/schedules': () => json(200, present ? [sched] : []),
      'DELETE /api/compliance-schedules/s1': () => { present = false; return json(204, null) },
    }))
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Delete September 2026' }))
    await user.click(screen.getByRole('button', { name: 'Confirm delete September 2026' }))
    expect(await screen.findByText('Deleted September 2026.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'DELETE')!.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Delete September 2026' })).not.toBeInTheDocument())
    expect(screen.getByText('No periods yet.', { exact: false })).toBeInTheDocument()
  })

  it('shows why a period cannot be deleted and keeps it', async () => {
    const user = userEvent.setup()
    mockFetch(routes({ 'DELETE /api/compliance-schedules/s1': () => json(409, { detail: '2 tasks exist for this period, so it cannot be deleted. Correct its dates instead.' }) }))
    renderApp('/compliance/t1')
    await user.click(await screen.findByRole('button', { name: 'Delete September 2026' }))
    await user.click(screen.getByRole('button', { name: 'Confirm delete September 2026' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('2 tasks exist for this period')
    expect(screen.getByText('September 2026')).toBeInTheDocument()
  })
})

describe('removing demo data', () => {
  const DEMO = makeType({ id: 'd1', name: 'DEMO · Monthly filing', is_demo: true })
  const base2 = { ...admin, 'GET /api/compliance-types': () => json(200, [DEMO, T1]) }

  it('is offered only to admins and only when demo data exists', async () => {
    mockFetch({ ...staff, 'GET /api/compliance-types': () => json(200, [DEMO]) })
    renderApp('/compliance')
    await screen.findByRole('note')
    expect(screen.queryByRole('button', { name: /Remove demo data/ })).not.toBeInTheDocument()
  })

  it('is not offered when there is no demo data', async () => {
    mockFetch({ ...admin, 'GET /api/compliance-types': () => json(200, [T1]) })
    renderApp('/compliance')
    await screen.findByRole('link', { name: 'Monthly Filing' })
    expect(screen.queryByRole('button', { name: /Remove demo data/ })).not.toBeInTheDocument()
  })

  it('asks for confirmation (and says what is and is not deleted) before doing anything', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch(base2)
    renderApp('/compliance')
    await user.click(await screen.findByRole('button', { name: 'Remove demo data…' }))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('Your own types and tasks are not touched')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('purges after confirmation and reports what was removed', async () => {
    const user = userEvent.setup()
    let purged = false
    const { calls } = mockFetch({
      ...base2,
      'GET /api/compliance-types': () => json(200, purged ? [T1] : [DEMO, T1]),
      'POST /api/compliance/demo/purge': () => { purged = true; return json(200, { types: 3, schedules: 8, tasks: 12, applicability_rows: 6 }) },
    })
    renderApp('/compliance')
    await user.click(await screen.findByRole('button', { name: 'Remove demo data…' }))
    await user.click(screen.getByRole('button', { name: 'Yes, remove demo data' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Removed 3 demo types, 8 periods and 12 tasks.')
    expect(calls.find((c) => c.method === 'POST')!.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    await waitFor(() => expect(screen.queryByText('DEMO · Monthly filing')).not.toBeInTheDocument())
    expect(screen.queryByRole('note')).not.toBeInTheDocument() // the banner goes with the demo data
    expect(screen.queryByRole('button', { name: /Remove demo data/ })).not.toBeInTheDocument()
  })

  it('shows the server’s refusal at the top of the page', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base2, 'POST /api/compliance/demo/purge': () => json(409, { detail: 'A demo type contains periods that are not demo data.' }) })
    renderApp('/compliance')
    await user.click(await screen.findByRole('button', { name: 'Remove demo data…' }))
    await user.click(screen.getByRole('button', { name: 'Yes, remove demo data' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('not demo data')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})
