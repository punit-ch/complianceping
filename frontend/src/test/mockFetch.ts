import { vi } from 'vitest'
import type { Client, ComplianceType, Page, Schedule, SessionInfo, Task, TaskSummary, UserDetail } from '../lib/types'

export interface RecordedCall {
  method: string
  path: string // pathname + query, without the origin
  headers: Headers
  body: unknown
}

type Handler = (call: RecordedCall) => Response | Promise<Response>

export function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

/**
 * Replaces global fetch. Routes are keyed "METHOD /path" (query string ignored unless the key
 * contains "?"). Unmatched requests fail the test loudly instead of hanging.
 */
export function mockFetch(routes: Record<string, Handler>) {
  const calls: RecordedCall[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    const method = (init?.method ?? 'GET').toUpperCase()
    const call: RecordedCall = {
      method,
      path: url.pathname + url.search,
      headers: new Headers(init?.headers),
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
    }
    calls.push(call)
    const handler = routes[`${method} ${call.path}`] ?? routes[`${method} ${url.pathname}`]
    if (!handler) throw new Error(`Unmocked request: ${method} ${call.path}`)
    return handler(call)
  })
  vi.stubGlobal('fetch', fn)
  return { calls, fn }
}

export const SESSION: SessionInfo = {
  user: { id: 'u1', email: 'asha@example.test', full_name: 'Asha Admin', role: 'admin' },
  firm: { id: 'f1', name: 'Demo & Associates', timezone: 'Asia/Kolkata' },
  csrf_token: 'csrf-token-abc',
}

export function makeClient(overrides: Partial<Client> = {}): Client {
  return {
    id: crypto.randomUUID(),
    name: 'Sharma Textiles',
    client_type: 'proprietorship',
    email: 'owner@sharma.example.com',
    phone: '+91 98765 43210',
    notes: null,
    assigned_user_id: null,
    archived_at: null,
    created_at: '2026-10-01T00:00:00Z',
    updated_at: '2026-10-01T00:00:00Z',
    ...overrides,
  }
}

export function clientsPage(items: Client[], total = items.length, page = 1): Page<Client> {
  return { items, total, page, page_size: 25 }
}

export function makeUser(overrides: Partial<UserDetail> = {}): UserDetail {
  return {
    id: crypto.randomUUID(),
    email: 'sam@example.test',
    full_name: 'Sam Staff',
    role: 'staff',
    is_active: true,
    last_login_at: null,
    created_at: '2026-10-01T00:00:00Z',
    ...overrides,
  }
}

export const STAFF_SESSION: SessionInfo = {
  ...SESSION,
  user: { id: 'u2', email: 'sam@example.test', full_name: 'Sam Staff', role: 'staff' },
}

export function makeType(overrides: Partial<ComplianceType> = {}): ComplianceType {
  return {
    id: crypto.randomUUID(),
    code: 'monthly-filing',
    name: 'Monthly Filing',
    frequency: 'monthly',
    is_active: true,
    is_demo: false,
    description: null,
    schedule_count: 0,
    client_count: 0,
    ...overrides,
  }
}

export function makeSchedule(overrides: Partial<Schedule> = {}): Schedule {
  return {
    id: crypto.randomUUID(),
    compliance_type_id: 't1',
    period_key: '2026-09',
    label: 'September 2026',
    period_start: '2026-09-01',
    period_end: '2026-09-30',
    due_date: '2026-10-20',
    source_note: 'Example note',
    is_demo: false,
    updated_at: '2026-10-01T00:00:00Z',
    ...overrides,
  }
}

export function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: crypto.randomUUID(),
    client_id: 'c1',
    client_name: 'Alpha Pvt Ltd',
    compliance_type_id: 't1',
    type_code: 'monthly-filing',
    type_name: 'Monthly Filing',
    schedule_id: 's1',
    period_key: '2026-10',
    period_label: 'October 2026',
    scheduled_due_date: '2026-11-05',
    due_date_override: null,
    override_reason: null,
    effective_due_date: '2026-11-05',
    status: 'overdue',
    days_until_due: -5,
    completed_at: null,
    is_demo: false,
    ...overrides,
  }
}

export function makeSummary(overrides: Partial<TaskSummary> = {}): TaskSummary {
  return { overdue: 2, due_soon: 3, upcoming: 4, completed: 1, today: '2026-11-10', due_soon_days: 7, ...overrides }
}
