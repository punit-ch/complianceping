export type Role = 'admin' | 'staff'

export interface User {
  id: string
  email: string
  full_name: string
  role: Role
}

export interface Firm {
  id: string
  name: string
  timezone: string
}

export interface SessionInfo {
  user: User
  firm: Firm
  csrf_token: string
}

export type ClientType =
  | 'individual'
  | 'huf'
  | 'proprietorship'
  | 'partnership'
  | 'llp'
  | 'company'
  | 'trust'
  | 'other'

export interface Client {
  id: string
  name: string
  client_type: ClientType
  email: string | null
  phone: string | null
  notes: string | null
  assigned_user_id: string | null
  archived_at: string | null
  created_at: string
  updated_at: string
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export type ClientStatusFilter = 'active' | 'archived' | 'all'

export interface ClientListParams {
  search: string
  status: ClientStatusFilter
  page: number
  pageSize: number
}

export interface UserDetail {
  id: string
  email: string
  full_name: string
  role: Role
  is_active: boolean
  last_login_at: string | null
  created_at: string
}

export interface NewUser {
  email: string
  full_name: string
  role: Role
  password: string
}

export interface ClientInput {
  name: string
  client_type: ClientType
  email: string | null
  phone: string | null
  notes: string | null
  assigned_user_id: string | null
}

export interface ImportIssue {
  row: number
  kind: 'error' | 'duplicate'
  column: string | null
  message: string
}

export interface ImportResult {
  dry_run: boolean
  committed: boolean
  total_rows: number
  importable_rows: number
  duplicate_rows: number
  error_rows: number
  imported: number
  issues: ImportIssue[]
  issues_truncated: boolean
  warnings: string[]
}

export type Frequency = 'monthly' | 'quarterly' | 'annual' | 'one_off'

export interface ComplianceTypeBrief {
  id: string
  code: string
  name: string
  frequency: Frequency
  is_active: boolean
  is_demo: boolean
}

export interface ComplianceType extends ComplianceTypeBrief {
  description: string | null
  schedule_count: number
  client_count: number
}

export interface Schedule {
  id: string
  compliance_type_id: string
  period_key: string
  label: string
  period_start: string
  period_end: string
  due_date: string
  source_note: string | null
  is_demo: boolean
  updated_at: string
}

export interface ScheduleInput {
  period_key: string
  label: string
  period_start: string
  period_end: string
  due_date: string
  source_note: string | null
}

export interface ApplyResult {
  matched_clients: number
  added: number
  already_applied: number
}

export type TaskStatus = 'upcoming' | 'due_soon' | 'overdue' | 'completed'
export type TaskStatusFilter = TaskStatus | 'open' | 'all'

export interface Task {
  id: string
  client_id: string
  client_name: string
  compliance_type_id: string
  type_code: string
  type_name: string
  schedule_id: string
  period_key: string
  period_label: string
  scheduled_due_date: string
  due_date_override: string | null
  override_reason: string | null
  effective_due_date: string
  status: TaskStatus
  days_until_due: number // negative when overdue
  completed_at: string | null
  is_demo: boolean
}

export interface TaskSummary {
  overdue: number
  due_soon: number
  upcoming: number
  completed: number
  today: string
  due_soon_days: number
}

export interface TaskListParams {
  status: TaskStatusFilter
  typeId: string
  assigneeId: string
  page: number
  pageSize: number
}

export interface GenerateResult {
  eligible_clients: number
  created: number
  already_existed: number
}

export interface PurgeResult {
  types: number
  schedules: number
  tasks: number
  applicability_rows: number
}

export interface FirmSettings {
  name: string
  timezone: string
  due_soon_days: number
}
