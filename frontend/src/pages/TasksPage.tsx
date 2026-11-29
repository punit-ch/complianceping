import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError, api } from '../lib/api'
import { formatDate } from '../lib/format'
import { useAsync } from '../lib/hooks'
import type { Task, TaskStatus, TaskStatusFilter } from '../lib/types'

const PAGE_SIZE = 25
const STATUS_VALUES: TaskStatusFilter[] = ['open', 'overdue', 'due_soon', 'upcoming', 'completed', 'all']

const STATUS_LABEL: Record<TaskStatus, string> = {
  overdue: 'Overdue',
  due_soon: 'Due soon',
  upcoming: 'Upcoming',
  completed: 'Completed',
}
const STATUS_STYLE: Record<TaskStatus, string> = {
  overdue: 'bg-red-100 text-red-800',
  due_soon: 'bg-amber-100 text-amber-900',
  upcoming: 'bg-blue-100 text-blue-800',
  completed: 'bg-green-100 text-green-800',
}

function parseStatus(value: string | null): TaskStatusFilter {
  return STATUS_VALUES.includes(value as TaskStatusFilter) ? (value as TaskStatusFilter) : 'open'
}
function parsePage(value: string | null): number {
  const n = Number(value)
  return Number.isInteger(n) && n >= 1 ? n : 1
}

function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Can’t reach the server. Check your connection and try again.'
}

function dueText(task: Task): string {
  if (task.status === 'completed') return 'Completed'
  const d = task.days_until_due
  if (d < 0) return `${-d} ${d === -1 ? 'day' : 'days'} overdue`
  if (d === 0) return 'Due today'
  return `in ${d} ${d === 1 ? 'day' : 'days'}`
}

const smallButton = 'rounded border border-slate-300 px-2 py-1 text-sm enabled:hover:bg-slate-50 disabled:opacity-50'

type Run = (action: () => Promise<string | void>) => Promise<void>

function TaskRow({ task, editing, busy, run, onEdit, onStopEditing }: {
  task: Task
  editing: boolean
  busy: boolean
  run: Run
  onEdit: () => void
  onStopEditing: () => void
}) {
  const [date, setDate] = useState(task.effective_due_date)
  const [reason, setReason] = useState('')
  const label = `${task.client_name} ${task.period_label}`

  function saveOverride(event: FormEvent) {
    event.preventDefault()
    void run(async () => {
      await api.setTaskOverride(task.id, date, reason.trim())
      onStopEditing()
      return `Due date changed for ${label}.`
    })
  }

  return (
    <>
      <tr className="border-b border-slate-100 align-top">
        <td className="px-4 py-2 font-medium">
          <Link to={`/clients/${task.client_id}`} className="text-blue-800 hover:underline">{task.client_name}</Link>
        </td>
        <td className="px-4 py-2">
          {task.type_name}
          {task.is_demo && <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-900">Demo</span>}
          <div className="text-xs text-slate-500">{task.period_label}</div>
        </td>
        <td className="px-4 py-2">
          <div className="font-medium">{formatDate(task.effective_due_date)}</div>
          {task.due_date_override && (
            <div className="mt-0.5 max-w-xs break-words text-xs text-slate-600">
              Changed from {formatDate(task.scheduled_due_date)}: {task.override_reason}
            </div>
          )}
        </td>
        <td className="px-4 py-2">
          <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_STYLE[task.status]}`}>{STATUS_LABEL[task.status]}</span>
          <div className="mt-0.5 text-xs text-slate-500">{dueText(task)}</div>
        </td>
        <td className="px-4 py-2">
          <div className="flex flex-wrap gap-2">
            {task.status === 'completed' ? (
              <button disabled={busy} aria-label={`Reopen ${label}`} className={smallButton}
                onClick={() => void run(async () => { await api.reopenTask(task.id); return `Reopened ${label}.` })}>
                Reopen
              </button>
            ) : (
              <>
                <button disabled={busy} aria-label={`Complete ${label}`} className={smallButton}
                  onClick={() => void run(async () => { await api.completeTask(task.id); return `Completed ${label}.` })}>
                  Complete
                </button>
                <button disabled={busy} aria-label={`Change due date for ${label}`} className={smallButton} onClick={onEdit}>
                  Change due date
                </button>
                {task.due_date_override && (
                  <button disabled={busy} aria-label={`Restore scheduled date for ${label}`} className={smallButton}
                    onClick={() => void run(async () => { await api.clearTaskOverride(task.id); return `Scheduled date restored for ${label}.` })}>
                    Restore date
                  </button>
                )}
              </>
            )}
          </div>
        </td>
      </tr>
      {editing && (
        <tr className="border-b border-slate-100 bg-blue-50/40">
          <td colSpan={5} className="px-4 py-3">
            <form onSubmit={saveOverride} className="flex flex-wrap items-end gap-3">
              <div>
                <label htmlFor={`ov-date-${task.id}`} className="block text-xs font-medium">New due date</label>
                <input id={`ov-date-${task.id}`} type="date" required value={date} onChange={(e) => setDate(e.target.value)}
                  className="mt-1 rounded border border-slate-300 px-2 py-1" />
              </div>
              <div className="min-w-64 flex-1">
                <label htmlFor={`ov-reason-${task.id}`} className="block text-xs font-medium">Reason (required, kept in the audit trail)</label>
                <input id={`ov-reason-${task.id}`} required minLength={3} maxLength={500} value={reason}
                  onChange={(e) => setReason(e.target.value)} placeholder="e.g. Extension granted by the department"
                  className="mt-1 w-full rounded border border-slate-300 px-2 py-1" />
              </div>
              <button type="submit" disabled={busy} className="rounded bg-blue-700 px-3 py-1 text-white hover:bg-blue-800 disabled:opacity-60">Save date</button>
              <button type="button" onClick={onStopEditing} className="rounded border border-slate-300 px-3 py-1">Cancel</button>
            </form>
          </td>
        </tr>
      )}
    </>
  )
}

export function TasksPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const status = parseStatus(searchParams.get('status'))
  const typeId = searchParams.get('type') ?? ''
  const assigneeId = searchParams.get('assignee') ?? ''
  const page = parsePage(searchParams.get('page'))

  // Filters live in the URL: the back button, bookmarks and links from other screens all work.
  function update(changes: Record<string, string>) {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      for (const [key, value] of Object.entries(changes)) {
        if (value === '' || (key === 'status' && value === 'open')) next.delete(key)
        else next.set(key, value)
      }
      if (!('page' in changes)) next.delete('page') // any filter change goes back to page 1
      return next
    })
  }

  const [version, setVersion] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)

  const types = useAsync((signal) => api.listComplianceTypes(false, signal), 'types')
  const users = useAsync((signal) => api.listUsers(signal), 'users')
  const summary = useAsync((signal) => api.taskSummary({ typeId, assigneeId }, signal), `${typeId}|${assigneeId}`, version)
  const tasks = useAsync(
    (signal) => api.listTasks({ status, typeId, assigneeId, page, pageSize: PAGE_SIZE }, signal),
    `${status}|${typeId}|${assigneeId}|${page}`,
    version,
  )

  const run: Run = async (action) => {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      const message = await action()
      if (message) setNotice(message)
    } catch (err) {
      setError(messageFor(err))
    } finally {
      setBusy(false)
      setVersion((v) => v + 1) // refresh the list AND the counts
    }
  }

  const counts = summary.status === 'ready' ? summary.data : null
  const chips: { key: TaskStatusFilter; label: string; count: number | null }[] = [
    { key: 'open', label: 'Open', count: counts ? counts.overdue + counts.due_soon + counts.upcoming : null },
    { key: 'overdue', label: 'Overdue', count: counts?.overdue ?? null },
    { key: 'due_soon', label: 'Due soon', count: counts?.due_soon ?? null },
    { key: 'upcoming', label: 'Upcoming', count: counts?.upcoming ?? null },
    { key: 'completed', label: 'Completed', count: counts?.completed ?? null },
  ]
  const filtersActive = typeId !== '' || assigneeId !== ''
  const select = 'mt-1 rounded border border-slate-300 px-3 py-2'

  return (
    <section>
      <h1 className="text-xl font-semibold">Tasks</h1>
      {counts && (
        <p className="mt-1 text-sm text-slate-600">
          As of {formatDate(counts.today)} · “due soon” means the next {counts.due_soon_days} days
        </p>
      )}

      <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Filter by status">
        {chips.map((chip) => (
          <button
            key={chip.key}
            aria-pressed={status === chip.key}
            onClick={() => update({ status: chip.key })}
            className={`rounded-full border px-4 py-1.5 text-sm ${status === chip.key ? 'border-blue-700 bg-blue-700 text-white' : 'border-slate-300 bg-white hover:bg-slate-50'}`}
          >
            {chip.label} <span className="ml-1 font-semibold">{chip.count ?? '–'}</span>
          </button>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap items-end gap-4">
        <div>
          <label htmlFor="task-type" className="block text-sm font-medium">Compliance type</label>
          <select id="task-type" value={typeId} onChange={(e) => update({ type: e.target.value })} className={select}>
            <option value="">All types</option>
            {types.status === 'ready' && types.data.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="task-assignee" className="block text-sm font-medium">Client assigned to</label>
          <select id="task-assignee" value={assigneeId} onChange={(e) => update({ assignee: e.target.value })} className={select}>
            <option value="">Anyone</option>
            {users.status === 'ready' && users.data.filter((u) => u.is_active).map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
          </select>
        </div>
      </div>

      {notice && <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">{notice}</p>}
      {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

      <div className="mt-4 rounded-lg border border-slate-200 bg-white" aria-busy={busy}>
        {tasks.status === 'loading' ? (
          <p role="status" className="p-6 text-slate-600">Loading tasks…</p>
        ) : tasks.status === 'error' ? (
          <div role="alert" className="p-6 text-center">
            <p className="text-red-800">Couldn’t load tasks: {messageFor(tasks.error)}</p>
            <button onClick={() => setVersion((v) => v + 1)} className="mt-3 rounded bg-blue-700 px-4 py-2 text-white hover:bg-blue-800">Try again</button>
          </div>
        ) : tasks.data.items.length === 0 ? (
          <div className="p-6 text-center text-slate-600">
            {tasks.data.total > 0 ? (
              <>
                <p>There are no tasks on this page.</p>
                <button onClick={() => update({ page: '' })} className="mt-3 rounded border border-slate-300 px-3 py-1.5 hover:bg-slate-50">Back to the first page</button>
              </>
            ) : status === 'open' && !filtersActive ? (
              <p>
                Nothing open. Tasks are created from a period’s page under{' '}
                <Link to="/compliance" className="text-blue-700 underline">Compliance types</Link> (“Generate tasks”).
              </p>
            ) : (
              <p>No tasks match these filters.</p>
            )}
          </div>
        ) : (
          <>
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">Client</th>
                  <th scope="col" className="px-4 py-2 font-medium">Compliance</th>
                  <th scope="col" className="px-4 py-2 font-medium">Due</th>
                  <th scope="col" className="px-4 py-2 font-medium">Status</th>
                  <th scope="col" className="px-4 py-2"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {tasks.data.items.map((task) => (
                  <TaskRow
                    key={`${task.id}:${task.effective_due_date}:${task.status}`}
                    task={task}
                    editing={editingId === task.id}
                    busy={busy}
                    run={run}
                    onEdit={() => setEditingId(task.id)}
                    onStopEditing={() => setEditingId(null)}
                  />
                ))}
              </tbody>
            </table>
            <nav aria-label="Pagination" className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-sm">
              <span>
                {tasks.data.total} {tasks.data.total === 1 ? 'task' : 'tasks'} · page {tasks.data.page} of {Math.max(1, Math.ceil(tasks.data.total / tasks.data.page_size))}
              </span>
              <span className="flex gap-2">
                <button onClick={() => update({ page: String(page - 1) })} disabled={page <= 1} className="rounded border border-slate-300 px-3 py-1 enabled:hover:bg-slate-50 disabled:opacity-50">Previous</button>
                <button onClick={() => update({ page: String(page + 1) })} disabled={page >= Math.ceil(tasks.data.total / tasks.data.page_size)} className="rounded border border-slate-300 px-3 py-1 enabled:hover:bg-slate-50 disabled:opacity-50">Next</button>
              </span>
            </nav>
          </>
        )}
      </div>
    </section>
  )
}
