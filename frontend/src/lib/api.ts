import type {
  ApplyResult,
  Client,
  ClientType,
  ComplianceType,
  ComplianceTypeBrief,
  FirmSettings,
  GenerateResult,
  PurgeResult,
  Task,
  TaskListParams,
  TaskSummary,
  Frequency,
  Schedule,
  ScheduleInput,
  ClientInput,
  ClientListParams,
  ImportResult,
  NewUser,
  Page,
  Role,
  SessionInfo,
  UserDetail,
} from './types'

export class ApiError extends Error {
  readonly status: number
  readonly retryAfterSeconds: number | null

  constructor(status: number, message: string, retryAfterSeconds: number | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfterSeconds = retryAfterSeconds
  }
}

// The CSRF token lives in memory only: never in localStorage/sessionStorage, where an XSS bug
// could read it. After a page reload it is fetched again from /auth/me.
let csrfToken: string | null = null
let onUnauthorized: (() => void) | null = null

export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

/** Called when a protected request returns 401 (e.g. the session expired mid-use). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler
}

// FastAPI returns {detail: "message"} or, for validation errors, {detail: [{msg: "..."}]}.
function extractMessage(body: unknown, status: number): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const messages = detail
        .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : ''))
        .filter(Boolean)
      if (messages.length > 0) return messages.join('; ')
    }
  }
  return `Request failed (${status})`
}

const AUTH_PATHS_WITHOUT_REDIRECT = new Set(['/auth/login', '/auth/me'])

async function request<T>(
  method: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE',
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken

  const response = await fetch(`/api${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
    signal,
  })

  if (response.status === 204) return undefined as T
  const data: unknown = await response.json().catch(() => null)

  if (!response.ok) {
    if (response.status === 401 && !AUTH_PATHS_WITHOUT_REDIRECT.has(path)) onUnauthorized?.()
    const retryAfter = Number(response.headers.get('Retry-After'))
    throw new ApiError(
      response.status,
      extractMessage(data, response.status),
      Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
    )
  }
  return data as T
}

export const api = {
  me: (signal?: AbortSignal) => request<SessionInfo>('GET', '/auth/me', undefined, signal),
  login: (email: string, password: string) =>
    request<SessionInfo>('POST', '/auth/login', { email, password }),
  logout: () => request<void>('POST', '/auth/logout'),
  getClient: (id: string, signal?: AbortSignal) => request<Client>('GET', `/clients/${id}`, undefined, signal),
  createClient: (input: ClientInput) => request<Client>('POST', '/clients', input),
  updateClient: (id: string, changes: Partial<ClientInput>) => request<Client>('PATCH', `/clients/${id}`, changes),
  archiveClient: (id: string) => request<Client>('POST', `/clients/${id}/archive`),
  restoreClient: (id: string) => request<Client>('POST', `/clients/${id}/restore`),
  importClients: (csvText: string, dryRun: boolean) =>
    request<ImportResult>('POST', '/clients/import', { csv_text: csvText, dry_run: dryRun }),
  listComplianceTypes: (includeInactive: boolean, signal?: AbortSignal) =>
    request<ComplianceType[]>('GET', `/compliance-types?include_inactive=${includeInactive}`, undefined, signal),
  createComplianceType: (input: { name: string; frequency: Frequency; description: string | null }) =>
    request<ComplianceType>('POST', '/compliance-types', input),
  updateComplianceType: (
    id: string,
    changes: { name?: string; frequency?: Frequency; description?: string | null; is_active?: boolean },
  ) => request<ComplianceType>('PATCH', `/compliance-types/${id}`, changes),
  listSchedules: (typeId: string, signal?: AbortSignal) =>
    request<Schedule[]>('GET', `/compliance-types/${typeId}/schedules`, undefined, signal),
  createSchedule: (typeId: string, input: ScheduleInput) =>
    request<Schedule>('POST', `/compliance-types/${typeId}/schedules`, input),
  bulkCreateSchedules: (typeId: string, schedules: ScheduleInput[]) =>
    request<Schedule[]>('POST', `/compliance-types/${typeId}/schedules/bulk`, { schedules }),
  updateSchedule: (id: string, changes: Partial<Omit<ScheduleInput, 'period_key'>>) =>
    request<Schedule>('PATCH', `/compliance-schedules/${id}`, changes),
  applyToClients: (typeId: string, selector: { all_active: boolean } | { client_types: ClientType[] }) =>
    request<ApplyResult>('POST', `/compliance-types/${typeId}/applicability`, selector),
  getClientComplianceTypes: (clientId: string, signal?: AbortSignal) =>
    request<ComplianceTypeBrief[]>('GET', `/clients/${clientId}/compliance-types`, undefined, signal),
  setClientComplianceTypes: (clientId: string, typeIds: string[]) =>
    request<ComplianceTypeBrief[]>('PUT', `/clients/${clientId}/compliance-types`, { type_ids: typeIds }),
  listTasks: (params: TaskListParams, signal?: AbortSignal) => {
    const query = new URLSearchParams({ status: params.status, page: String(params.page), page_size: String(params.pageSize) })
    if (params.typeId) query.set('compliance_type_id', params.typeId)
    if (params.assigneeId) query.set('assigned_user_id', params.assigneeId)
    return request<Page<Task>>('GET', `/compliance-tasks?${query.toString()}`, undefined, signal)
  },
  taskSummary: (filters: { typeId: string; assigneeId: string }, signal?: AbortSignal) => {
    const query = new URLSearchParams()
    if (filters.typeId) query.set('compliance_type_id', filters.typeId)
    if (filters.assigneeId) query.set('assigned_user_id', filters.assigneeId)
    return request<TaskSummary>('GET', `/compliance-tasks/summary?${query.toString()}`, undefined, signal)
  },
  completeTask: (id: string) => request<Task>('POST', `/compliance-tasks/${id}/complete`),
  reopenTask: (id: string) => request<Task>('POST', `/compliance-tasks/${id}/reopen`),
  setTaskOverride: (id: string, dueDate: string, reason: string) =>
    request<Task>('PUT', `/compliance-tasks/${id}/due-date-override`, { due_date: dueDate, reason }),
  clearTaskOverride: (id: string) => request<Task>('DELETE', `/compliance-tasks/${id}/due-date-override`),
  generateTasks: (scheduleId: string) => request<GenerateResult>('POST', `/compliance-schedules/${scheduleId}/generate-tasks`),
  deleteSchedule: (scheduleId: string) => request<void>('DELETE', `/compliance-schedules/${scheduleId}`),
  purgeDemoData: () => request<PurgeResult>('POST', '/compliance/demo/purge'),
  getFirmSettings: (signal?: AbortSignal) => request<FirmSettings>('GET', '/firm/settings', undefined, signal),
  updateFirmSettings: (changes: { due_soon_days?: number; timezone?: string }) =>
    request<FirmSettings>('PATCH', '/firm/settings', changes),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>('POST', '/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    }),
  listUsers: (signal?: AbortSignal) => request<UserDetail[]>('GET', '/users', undefined, signal),
  createUser: (user: NewUser) => request<UserDetail>('POST', '/users', user),
  updateUser: (id: string, changes: { full_name?: string; role?: Role; is_active?: boolean }) =>
    request<UserDetail>('PATCH', `/users/${id}`, changes),
  resetUserPassword: (id: string, newPassword: string) =>
    request<void>('POST', `/users/${id}/reset-password`, { new_password: newPassword }),
  listClients: (params: ClientListParams, signal?: AbortSignal) => {
    const query = new URLSearchParams({
      status: params.status,
      page: String(params.page),
      page_size: String(params.pageSize),
    })
    if (params.search.trim()) query.set('search', params.search.trim())
    return request<Page<Client>>('GET', `/clients?${query.toString()}`, undefined, signal)
  },
}
