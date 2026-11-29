import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { DemoBanner } from '../components/DemoBanner'
import { ApiError, api } from '../lib/api'
import { FREQUENCY_LABELS, formatDate } from '../lib/format'
import { useAsync } from '../lib/hooks'
import { generatePeriods, type PeriodDraft } from '../lib/periods'
import type { ClientType, ComplianceType, Frequency, Schedule, ScheduleInput } from '../lib/types'
import { TYPE_OPTIONS } from './ClientFormPage'

function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Can’t reach the server. Check your connection and try again.'
}

const input = 'mt-1 w-full rounded border border-slate-300 px-3 py-2'
const smallInput = 'mt-1 rounded border border-slate-300 px-2 py-1'
const primary = 'rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60'
const secondary = 'rounded border border-slate-300 px-3 py-1.5 enabled:hover:bg-slate-50 disabled:opacity-60'

type Run = (action: () => Promise<string | void>) => Promise<void>

// ---- one schedule row, viewable or editable ---------------------------------------------

function ScheduleRow({ schedule, isAdmin, run }: { schedule: Schedule; isAdmin: boolean; run: Run }) {
  const [editing, setEditing] = useState(false)
  const [label, setLabel] = useState(schedule.label)
  const [due, setDue] = useState(schedule.due_date)
  const [note, setNote] = useState(schedule.source_note ?? '')
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  function generate() {
    void run(async () => {
      const r = await api.generateTasks(schedule.id)
      if (r.eligible_clients === 0) return 'No active clients have this type yet. Apply it to clients first.'
      const created = `Created ${r.created} ${r.created === 1 ? 'task' : 'tasks'} for ${schedule.label}`
      return r.already_existed > 0 ? `${created} (${r.already_existed} already existed).` : `${created}.`
    })
  }

  function save(event: FormEvent) {
    event.preventDefault()
    const changes: Partial<ScheduleInput> = {}
    if (label.trim() !== schedule.label) changes.label = label.trim()
    if (due !== schedule.due_date) changes.due_date = due
    if ((note.trim() || null) !== schedule.source_note) changes.source_note = note.trim() || null
    if (Object.keys(changes).length === 0) return setEditing(false)
    void run(async () => {
      await api.updateSchedule(schedule.id, changes)
      setEditing(false)
      return `Updated ${schedule.label}.`
    })
  }

  if (editing) {
    return (
      <tr className="border-b border-slate-100 bg-blue-50/40">
        <td colSpan={5} className="px-4 py-3">
          <form onSubmit={save} className="flex flex-wrap items-end gap-3">
            <div>
              <label htmlFor={`label-${schedule.id}`} className="block text-xs font-medium">Label</label>
              <input id={`label-${schedule.id}`} aria-label={`Label for ${schedule.label}`} required value={label} onChange={(e) => setLabel(e.target.value)} className={smallInput} />
            </div>
            <div>
              <label htmlFor={`due-${schedule.id}`} className="block text-xs font-medium">Due date</label>
              <input id={`due-${schedule.id}`} aria-label={`Due date for ${schedule.label}`} type="date" required value={due} onChange={(e) => setDue(e.target.value)} className={smallInput} />
            </div>
            <div className="min-w-64 flex-1">
              <label htmlFor={`note-${schedule.id}`} className="block text-xs font-medium">Source of this date</label>
              <input id={`note-${schedule.id}`} aria-label={`Source of date for ${schedule.label}`} value={note} onChange={(e) => setNote(e.target.value)} className={`${smallInput} w-full`} />
            </div>
            <button type="submit" className="rounded bg-blue-700 px-3 py-1 text-white hover:bg-blue-800">Save</button>
            <button type="button" onClick={() => setEditing(false)} className="rounded border border-slate-300 px-3 py-1">Cancel</button>
          </form>
        </td>
      </tr>
    )
  }
  return (
    <tr className="border-b border-slate-100 last:border-0">
      <td className="px-4 py-2 font-medium">{schedule.label}<span className="ml-2 text-xs font-normal text-slate-500">{schedule.period_key}</span></td>
      <td className="px-4 py-2">{formatDate(schedule.period_start)} – {formatDate(schedule.period_end)}</td>
      <td className="px-4 py-2 font-medium">{formatDate(schedule.due_date)}</td>
      <td className="px-4 py-2 text-slate-600">{schedule.source_note ?? <span className="text-amber-700">No source noted</span>}</td>
      <td className="px-4 py-2 text-right">
        {isAdmin && (
          <div className="flex flex-wrap justify-end gap-2">
            <button onClick={generate} aria-label={`Generate tasks for ${schedule.label}`} className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50">Generate tasks</button>
            <button onClick={() => setEditing(true)} aria-label={`Edit ${schedule.label}`} className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50">Edit</button>
            {confirmingDelete ? (
              <span className="flex items-center gap-2 rounded border border-red-200 bg-red-50 px-2 py-1 text-sm">
                Delete {schedule.label}?
                <button
                  onClick={() => void run(async () => { await api.deleteSchedule(schedule.id); return `Deleted ${schedule.label}.` })}
                  aria-label={`Confirm delete ${schedule.label}`}
                  className="rounded bg-red-700 px-2 py-0.5 text-white hover:bg-red-800"
                >
                  Yes, delete
                </button>
                <button onClick={() => setConfirmingDelete(false)} className="rounded border border-slate-300 bg-white px-2 py-0.5">Cancel</button>
              </span>
            ) : (
              <button onClick={() => setConfirmingDelete(true)} aria-label={`Delete ${schedule.label}`} className="rounded border border-slate-300 px-2 py-1 text-red-800 hover:bg-red-50">Delete</button>
            )}
          </div>
        )}
      </td>
    </tr>
  )
}

// ---- generator: preview first, save only after confirming -------------------------------

function PeriodGenerator({ type, run, onSaved }: { type: ComplianceType; run: Run; onSaved: () => void }) {
  const thisYear = new Date().getFullYear()
  const [startYear, setStartYear] = useState(String(thisYear))
  const [startMonth, setStartMonth] = useState(type.frequency === 'annual' ? '4' : '1')
  const [count, setCount] = useState(type.frequency === 'monthly' ? '12' : type.frequency === 'quarterly' ? '4' : '2')
  const [dueMonthsAfter, setDueMonthsAfter] = useState('1')
  const [dueDay, setDueDay] = useState('20')
  const [sourceNote, setSourceNote] = useState('')
  const [preview, setPreview] = useState<PeriodDraft[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  if (type.frequency === 'one_off') return null
  const frequency = type.frequency as Exclude<Frequency, 'one_off'>

  function onPreview(event: FormEvent) {
    event.preventDefault()
    const result = generatePeriods({
      frequency, startYear: Number(startYear), startMonth: Number(startMonth), count: Number(count),
      dueMonthsAfter: Number(dueMonthsAfter), dueDay: Number(dueDay), sourceNote,
    })
    if (result.ok) { setPreview(result.drafts); setProblem(null) } else { setPreview(null); setProblem(result.error) }
  }

  return (
    <div className="mt-8">
      <h2 className="font-medium">Add several periods at once</h2>
      <p className="mt-1 text-sm text-slate-600">
        Enter your firm’s rule, check the preview, then save. You can edit any date afterwards. Verify every date
        against the official notification.
      </p>
      <form onSubmit={onPreview} className="mt-3 grid max-w-3xl gap-4 rounded-lg border border-slate-200 bg-white p-6 sm:grid-cols-3">
        <div>
          <label htmlFor="gen-year" className="block text-sm font-medium">First period starts in (year)</label>
          <input id="gen-year" type="number" value={startYear} onChange={(e) => setStartYear(e.target.value)} className={input} />
        </div>
        <div>
          <label htmlFor="gen-month" className="block text-sm font-medium">{frequency === 'annual' ? 'Year starts in' : 'First month'}</label>
          <select id="gen-month" value={startMonth} onChange={(e) => setStartMonth(e.target.value)} className={input}>
            {['January','February','March','April','May','June','July','August','September','October','November','December'].map((m, i) => (
              <option key={m} value={i + 1}>{m}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="gen-count" className="block text-sm font-medium">Number of periods</label>
          <input id="gen-count" type="number" value={count} onChange={(e) => setCount(e.target.value)} className={input} />
        </div>
        <div>
          <label htmlFor="gen-after" className="block text-sm font-medium">Due … months after the period ends</label>
          <input id="gen-after" type="number" value={dueMonthsAfter} onChange={(e) => setDueMonthsAfter(e.target.value)} className={input} />
        </div>
        <div>
          <label htmlFor="gen-day" className="block text-sm font-medium">… on day of month</label>
          <input id="gen-day" type="number" value={dueDay} onChange={(e) => setDueDay(e.target.value)} className={input} />
        </div>
        <div>
          <label htmlFor="gen-note" className="block text-sm font-medium">Source of these dates</label>
          <input id="gen-note" value={sourceNote} onChange={(e) => setSourceNote(e.target.value)} className={input} />
        </div>
        <div className="sm:col-span-3">
          <button type="submit" className={secondary}>Preview periods</button>
        </div>
      </form>
      {problem && <p role="alert" className="mt-3 text-sm text-red-800">{problem}</p>}
      {preview && (
        <div className="mt-4 max-w-3xl rounded-lg border border-slate-200 bg-white" aria-label="Preview">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
              <tr><th className="px-4 py-2 font-medium">Period</th><th className="px-4 py-2 font-medium">Covers</th><th className="px-4 py-2 font-medium">Due</th></tr>
            </thead>
            <tbody>
              {preview.map((d) => (
                <tr key={d.period_key} className="border-b border-slate-100 last:border-0">
                  <td className="px-4 py-1.5">{d.label}</td>
                  <td className="px-4 py-1.5">{formatDate(d.period_start)} – {formatDate(d.period_end)}</td>
                  <td className="px-4 py-1.5 font-medium">{formatDate(d.due_date)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="border-t border-slate-200 p-4">
            <button
              onClick={() => void run(async () => {
                await api.bulkCreateSchedules(type.id, preview)
                setPreview(null)
                onSaved()
                return `Saved ${preview.length} periods.`
              })}
              className={primary}
            >
              Save {preview.length} {preview.length === 1 ? 'period' : 'periods'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

// ---- apply to clients ---------------------------------------------------------------------

function ApplyPanel({ type, run }: { type: ComplianceType; run: Run }) {
  const [mode, setMode] = useState<'all' | 'types'>('all')
  const [chosen, setChosen] = useState<ClientType[]>([])
  const canSubmit = mode === 'all' || chosen.length > 0

  return (
    <div className="mt-8">
      <h2 className="font-medium">Apply to clients</h2>
      <p className="mt-1 text-sm text-slate-600">Adds this type to existing active clients. Clients that already have it are left alone.</p>
      <div className="mt-3 max-w-xl rounded-lg border border-slate-200 bg-white p-6">
        <fieldset>
          <legend className="sr-only">Which clients</legend>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="apply-mode" checked={mode === 'all'} onChange={() => setMode('all')} /> All active clients
          </label>
          <label className="mt-2 flex items-center gap-2 text-sm">
            <input type="radio" name="apply-mode" checked={mode === 'types'} onChange={() => setMode('types')} /> Only clients of certain types
          </label>
          {mode === 'types' && (
            <div className="mt-2 grid grid-cols-2 gap-1 pl-6 text-sm">
              {TYPE_OPTIONS.map((o) => (
                <label key={o.value} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={chosen.includes(o.value)}
                    onChange={(e) => setChosen((c) => (e.target.checked ? [...c, o.value] : c.filter((v) => v !== o.value)))}
                  />
                  {o.label}
                </label>
              ))}
            </div>
          )}
        </fieldset>
        <button
          disabled={!canSubmit || !type.is_active}
          onClick={() => void run(async () => {
            const result = await api.applyToClients(type.id, mode === 'all' ? { all_active: true } : { client_types: chosen })
            return `Applied to ${result.added} ${result.added === 1 ? 'client' : 'clients'}` +
              (result.already_applied > 0 ? ` (${result.already_applied} already had it)` : '') + '.'
          })}
          className={`mt-4 ${primary}`}
        >
          Apply
        </button>
        {!type.is_active && <p className="mt-2 text-sm text-slate-600">Reactivate this type before applying it.</p>}
      </div>
    </div>
  )
}

// ---- page ---------------------------------------------------------------------------------

export function ComplianceTypePage() {
  const { id = '' } = useParams()
  const { state } = useAuth()
  const isAdmin = state.status === 'authenticated' && state.user.role === 'admin'
  const [version, setVersion] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const types = useAsync((signal) => api.listComplianceTypes(true, signal), 'types', version)
  const schedules = useAsync((signal) => api.listSchedules(id, signal), id, version)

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
      setVersion((v) => v + 1)
    }
  }

  if (types.status === 'error' || schedules.status === 'error') {
    const failure = types.status === 'error' ? types.error : schedules.status === 'error' ? schedules.error : null
    const notFound = failure instanceof ApiError && failure.status === 404
    return (
      <div role="alert" className="mx-auto mt-16 max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center">
        <p className="font-medium">{notFound ? 'Compliance type not found' : `Couldn’t load this page: ${messageFor(failure)}`}</p>
        <Link to="/compliance" className="mt-4 inline-block text-blue-700 underline">Back to compliance types</Link>
      </div>
    )
  }
  if (types.status === 'loading' || schedules.status === 'loading') return <p role="status" className="text-slate-600">Loading…</p>

  const type = types.data.find((t) => t.id === id)
  if (!type) {
    return (
      <div role="alert" className="mx-auto mt-16 max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center">
        <p className="font-medium">Compliance type not found</p>
        <Link to="/compliance" className="mt-4 inline-block text-blue-700 underline">Back to compliance types</Link>
      </div>
    )
  }

  return <TypeDetail key={`${type.id}:${type.name}:${type.frequency}:${type.is_active}`} type={type} schedules={schedules.data}
    isAdmin={isAdmin} busy={busy} notice={notice} error={error} run={run} onSaved={() => setVersion((v) => v + 1)} />
}

interface DetailProps {
  type: ComplianceType
  schedules: Schedule[]
  isAdmin: boolean
  busy: boolean
  notice: string | null
  error: string | null
  run: Run
  onSaved: () => void
}

function TypeDetail({ type, schedules, isAdmin, busy, notice, error, run, onSaved }: DetailProps) {
  const [name, setName] = useState(type.name)
  const [description, setDescription] = useState(type.description ?? '')
  const [frequency, setFrequency] = useState<Frequency>(type.frequency)

  const [key, setKey] = useState('')
  const [label, setLabel] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [due, setDue] = useState('')
  const [note, setNote] = useState('')

  function saveType(event: FormEvent) {
    event.preventDefault()
    const changes: { name?: string; description?: string | null; frequency?: Frequency } = {}
    if (name.trim() !== type.name) changes.name = name.trim()
    if ((description.trim() || null) !== type.description) changes.description = description.trim() || null
    if (frequency !== type.frequency) changes.frequency = frequency
    if (Object.keys(changes).length === 0) return
    void run(async () => { await api.updateComplianceType(type.id, changes); return 'Saved.' })
  }

  function addPeriod(event: FormEvent) {
    event.preventDefault()
    void run(async () => {
      await api.createSchedule(type.id, {
        period_key: key.trim(), label: label.trim(), period_start: start, period_end: end, due_date: due, source_note: note.trim() || null,
      })
      setKey(''); setLabel(''); setStart(''); setEnd(''); setDue(''); setNote('')
      return `Added ${label.trim()}.`
    })
  }

  return (
    <section>
      <p className="text-sm"><Link to="/compliance" className="text-blue-700 underline">← Compliance types</Link></p>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{type.name}</h1>
        <span className="text-sm text-slate-500">{type.code} · {FREQUENCY_LABELS[type.frequency]}</span>
        {type.is_demo && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-900">Demo</span>}
        <span className={`rounded px-1.5 py-0.5 text-xs ${type.is_active ? 'bg-green-100 text-green-800' : 'bg-slate-200 text-slate-700'}`}>{type.is_active ? 'Active' : 'Inactive'}</span>
      </div>
      {(type.is_demo || schedules.some((s) => s.is_demo)) && <DemoBanner />}
      {notice && <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">{notice}</p>}
      {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

      <h2 className="mt-6 font-medium">Periods and due dates</h2>
      <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200 bg-white">
        {schedules.length === 0 ? (
          <p className="p-6 text-center text-slate-600">No periods yet.{isAdmin ? ' Add them below.' : ''}</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">Period</th>
                <th scope="col" className="px-4 py-2 font-medium">Covers</th>
                <th scope="col" className="px-4 py-2 font-medium">Due date</th>
                <th scope="col" className="px-4 py-2 font-medium">Source of date</th>
                <th scope="col" className="px-4 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {schedules.map((s) => <ScheduleRow key={`${s.id}:${s.updated_at}`} schedule={s} isAdmin={isAdmin} run={run} />)}
            </tbody>
          </table>
        )}
      </div>

      {isAdmin ? (
        <>
          <h2 className="mt-8 font-medium">Add one period</h2>
          <form onSubmit={addPeriod} className="mt-3 grid max-w-3xl gap-4 rounded-lg border border-slate-200 bg-white p-6 sm:grid-cols-3">
            <div><label htmlFor="p-key" className="block text-sm font-medium">Period key</label>
              <input id="p-key" required maxLength={32} placeholder="e.g. 2026-09" value={key} onChange={(e) => setKey(e.target.value)} className={input} /></div>
            <div className="sm:col-span-2"><label htmlFor="p-label" className="block text-sm font-medium">Label</label>
              <input id="p-label" required maxLength={200} value={label} onChange={(e) => setLabel(e.target.value)} className={input} /></div>
            <div><label htmlFor="p-start" className="block text-sm font-medium">Period start</label>
              <input id="p-start" type="date" required value={start} onChange={(e) => setStart(e.target.value)} className={input} /></div>
            <div><label htmlFor="p-end" className="block text-sm font-medium">Period end</label>
              <input id="p-end" type="date" required value={end} onChange={(e) => setEnd(e.target.value)} className={input} /></div>
            <div><label htmlFor="p-due" className="block text-sm font-medium">Due date</label>
              <input id="p-due" type="date" required value={due} onChange={(e) => setDue(e.target.value)} className={input} /></div>
            <div className="sm:col-span-3"><label htmlFor="p-note" className="block text-sm font-medium">Source of this date (recommended)</label>
              <input id="p-note" maxLength={500} placeholder="e.g. notification number and date" value={note} onChange={(e) => setNote(e.target.value)} className={input} /></div>
            <div className="sm:col-span-3"><button type="submit" disabled={busy || !type.is_active} className={primary}>Add period</button>
              {!type.is_active && <span className="ml-3 text-sm text-slate-600">Reactivate this type to add periods.</span>}</div>
          </form>

          {type.is_active && <PeriodGenerator type={type} run={run} onSaved={onSaved} />}
          <ApplyPanel type={type} run={run} />

          <h2 className="mt-8 font-medium">Type settings</h2>
          <form onSubmit={saveType} className="mt-3 grid max-w-3xl gap-4 rounded-lg border border-slate-200 bg-white p-6 sm:grid-cols-2">
            <div><label htmlFor="t-name" className="block text-sm font-medium">Name</label>
              <input id="t-name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} className={input} /></div>
            <div><label htmlFor="t-freq" className="block text-sm font-medium">Frequency</label>
              <select id="t-freq" value={frequency} onChange={(e) => setFrequency(e.target.value as Frequency)} className={input}>
                {(Object.keys(FREQUENCY_LABELS) as Frequency[]).map((f) => <option key={f} value={f}>{FREQUENCY_LABELS[f]}</option>)}
              </select></div>
            <div className="sm:col-span-2"><label htmlFor="t-desc" className="block text-sm font-medium">Description</label>
              <textarea id="t-desc" rows={2} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} className={input} /></div>
            <div className="flex gap-3 sm:col-span-2">
              <button type="submit" disabled={busy} className={primary}>Save changes</button>
              <button type="button" disabled={busy} className={secondary}
                onClick={() => void run(async () => { await api.updateComplianceType(type.id, { is_active: !type.is_active }); return type.is_active ? 'Deactivated.' : 'Reactivated.' })}>
                {type.is_active ? 'Deactivate' : 'Reactivate'}
              </button>
            </div>
          </form>
        </>
      ) : (
        <p className="mt-6 text-sm text-slate-600">Only administrators can change periods and due dates.</p>
      )}
    </section>
  )
}
