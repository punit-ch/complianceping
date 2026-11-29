import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { DemoBanner } from '../components/DemoBanner'
import { ApiError, api } from '../lib/api'
import { FREQUENCY_LABELS } from '../lib/format'
import { useAsync } from '../lib/hooks'
import type { Frequency } from '../lib/types'

function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Can’t reach the server. Check your connection and try again.'
}

const inputClass = 'mt-1 w-full rounded border border-slate-300 px-3 py-2'

export function CompliancePage() {
  const { state } = useAuth()
  const isAdmin = state.status === 'authenticated' && state.user.role === 'admin'
  const [showInactive, setShowInactive] = useState(false)
  const [version, setVersion] = useState(0)
  const types = useAsync((signal) => api.listComplianceTypes(showInactive, signal), `${showInactive}`, version)

  const [name, setName] = useState('')
  const [frequency, setFrequency] = useState<Frequency>('monthly')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmingPurge, setConfirmingPurge] = useState(false)

  async function onAdd(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      await api.createComplianceType({ name: name.trim(), frequency, description: description.trim() || null })
      setNotice(`Added ${name.trim()}. Open it to enter its periods and due dates.`)
      setName('')
      setDescription('')
      setVersion((v) => v + 1)
    } catch (err) {
      setError(messageFor(err))
    } finally {
      setBusy(false)
    }
  }

  async function purgeDemo() {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      const r = await api.purgeDemoData()
      setNotice(`Removed ${r.types} demo types, ${r.schedules} periods and ${r.tasks} tasks.`)
      setConfirmingPurge(false)
    } catch (err) {
      setError(messageFor(err))
      setConfirmingPurge(false)
    } finally {
      setBusy(false)
      setVersion((v) => v + 1)
    }
  }

  const hasDemo = types.status === 'ready' && types.data.some((t) => t.is_demo)

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Compliance types</h1>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          Show inactive
        </label>
      </div>
      <p className="mt-2 text-sm text-slate-600">
        Your firm defines what it tracks and when each period is due. CompliancePing contains no built-in deadlines.
      </p>

      {hasDemo && <DemoBanner />}
      {hasDemo && isAdmin && (
        <div className="mt-3">
          {confirmingPurge ? (
            <div role="alertdialog" aria-label="Confirm removing demo data" className="rounded border border-red-200 bg-red-50 p-4 text-sm">
              <p>
                This permanently deletes every <strong>DEMO</strong> type, its periods and its tasks. Your own types and
                tasks are not touched.
              </p>
              <div className="mt-3 flex gap-2">
                <button onClick={() => void purgeDemo()} disabled={busy} className="rounded bg-red-700 px-3 py-1.5 font-medium text-white hover:bg-red-800 disabled:opacity-60">Yes, remove demo data</button>
                <button onClick={() => setConfirmingPurge(false)} className="rounded border border-slate-300 bg-white px-3 py-1.5">Cancel</button>
              </div>
            </div>
          ) : (
            <button onClick={() => setConfirmingPurge(true)} className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">Remove demo data…</button>
          )}
        </div>
      )}
      {notice && <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">{notice}</p>}
      {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

      <div className="mt-4 rounded-lg border border-slate-200 bg-white">
        {types.status === 'loading' ? (
          <p role="status" className="p-6 text-slate-600">Loading…</p>
        ) : types.status === 'error' ? (
          <div role="alert" className="p-6 text-center">
            <p className="text-red-800">Couldn’t load compliance types: {messageFor(types.error)}</p>
            <button onClick={() => setVersion((v) => v + 1)} className="mt-3 rounded bg-blue-700 px-4 py-2 text-white hover:bg-blue-800">Try again</button>
          </div>
        ) : types.data.length === 0 ? (
          <p className="p-6 text-center text-slate-600">
            No compliance types yet.{isAdmin ? ' Add one below.' : ' An administrator needs to add them.'}
          </p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">Name</th>
                <th scope="col" className="px-4 py-2 font-medium">Frequency</th>
                <th scope="col" className="px-4 py-2 font-medium">Periods</th>
                <th scope="col" className="px-4 py-2 font-medium">Clients</th>
                <th scope="col" className="px-4 py-2 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {types.data.map((t) => (
                <tr key={t.id} className="border-b border-slate-100 last:border-0">
                  <td className="px-4 py-2 font-medium">
                    <Link to={`/compliance/${t.id}`} className="text-blue-800 hover:underline">{t.name}</Link>
                    {t.is_demo && <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-normal text-amber-900">Demo</span>}
                  </td>
                  <td className="px-4 py-2">{FREQUENCY_LABELS[t.frequency]}</td>
                  <td className="px-4 py-2">{t.schedule_count}</td>
                  <td className="px-4 py-2">{t.client_count}</td>
                  <td className="px-4 py-2">
                    <span className={`rounded px-1.5 py-0.5 text-xs ${t.is_active ? 'bg-green-100 text-green-800' : 'bg-slate-200 text-slate-700'}`}>
                      {t.is_active ? 'Active' : 'Inactive'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {isAdmin ? (
        <>
          <h2 className="mt-8 font-medium">Add a compliance type</h2>
          <form onSubmit={onAdd} className="mt-3 grid max-w-2xl gap-4 rounded-lg border border-slate-200 bg-white p-6 sm:grid-cols-2">
            <div>
              <label htmlFor="type-name" className="block text-sm font-medium">Name</label>
              <input id="type-name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} className={inputClass} />
            </div>
            <div>
              <label htmlFor="type-frequency" className="block text-sm font-medium">Frequency</label>
              <select id="type-frequency" value={frequency} onChange={(e) => setFrequency(e.target.value as Frequency)} className={inputClass}>
                {(Object.keys(FREQUENCY_LABELS) as Frequency[]).map((f) => <option key={f} value={f}>{FREQUENCY_LABELS[f]}</option>)}
              </select>
            </div>
            <div className="sm:col-span-2">
              <label htmlFor="type-description" className="block text-sm font-medium">Description (optional)</label>
              <textarea id="type-description" rows={2} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} className={inputClass} />
            </div>
            <div className="sm:col-span-2">
              <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">Add compliance type</button>
            </div>
          </form>
        </>
      ) : (
        <p className="mt-6 text-sm text-slate-600">Only administrators can add or change compliance types and due dates.</p>
      )}
    </section>
  )
}
