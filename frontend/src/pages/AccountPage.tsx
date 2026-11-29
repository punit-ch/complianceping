import { useState, type FormEvent } from 'react'
import { useAuth } from '../auth/AuthContext'
import { ApiError, api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import type { FirmSettings } from '../lib/types'

const MIN_LENGTH = 12

function messageFor(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many failed attempts. Please try again later.'
    return error.message // the server's wording is already user-friendly (e.g. "Current password is incorrect")
  }
  return 'Can’t reach the server. Check your connection and try again.'
}

// The confirmation message is owned by the parent: this form remounts (fresh values) after every
// successful save, and would otherwise erase its own "Saved" message the instant it appears.
function FirmSettingsForm({ settings, isAdmin, notice, onNotice, onSaved }: {
  settings: FirmSettings
  isAdmin: boolean
  notice: string | null
  onNotice: (message: string | null) => void
  onSaved: () => void
}) {
  const [days, setDays] = useState(String(settings.due_soon_days))
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    onNotice(null)
    const value = Number(days)
    if (!Number.isInteger(value) || value < 1 || value > 90) return setError('Enter a whole number of days from 1 to 90.')
    if (value === settings.due_soon_days) return onNotice('No changes to save.')
    setBusy(true)
    try {
      await api.updateFirmSettings({ due_soon_days: value })
      onNotice('Saved. Task statuses now use the new window.')
      onSaved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Can’t reach the server. Check your connection and try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={onSubmit} className="mt-3 space-y-4 rounded-lg border border-slate-200 bg-white p-6">
      {error && <p role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {notice && <p role="status" className="rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">{notice}</p>}
      <p className="text-sm text-slate-600">
        <strong>{settings.name}</strong> works in the <strong>{settings.timezone}</strong> timezone. A task becomes
        overdue at midnight there, not at midnight on the server.
      </p>
      <div>
        <label htmlFor="due-soon-days" className="block text-sm font-medium">“Due soon” window (days)</label>
        <input id="due-soon-days" type="number" min={1} max={90} disabled={!isAdmin} value={days} onChange={(e) => setDays(e.target.value)}
          className="mt-1 w-28 rounded border border-slate-300 px-3 py-2 disabled:bg-slate-100 disabled:text-slate-500" />
        <p className="mt-1 text-xs text-slate-500">
          A task is “due soon” from today until this many days ahead.{!isAdmin && ' Only administrators can change it.'}
        </p>
      </div>
      {isAdmin && (
        <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">
          {busy ? 'Saving…' : 'Save settings'}
        </button>
      )}
    </form>
  )
}

function FirmSettingsCard() {
  const { state } = useAuth()
  const isAdmin = state.status === 'authenticated' && state.user.role === 'admin'
  const [version, setVersion] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const settings = useAsync((signal) => api.getFirmSettings(signal), 'firm-settings', version)
  return (
    <>
      <h2 className="mt-10 font-medium">Firm settings</h2>
      {settings.status === 'loading' && <p role="status" className="mt-3 text-sm text-slate-600">Loading…</p>}
      {settings.status === 'error' && (
        <p role="alert" className="mt-3 text-sm text-red-800">
          Couldn’t load firm settings: {settings.error instanceof ApiError ? settings.error.message : 'network error'}
        </p>
      )}
      {settings.status === 'ready' && (
        <FirmSettingsForm key={settings.data.due_soon_days} settings={settings.data} isAdmin={isAdmin} notice={notice} onNotice={setNotice} onSaved={() => setVersion((v) => v + 1)} />
      )}
    </>
  )
}

export function AccountPage() {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setDone(false)
    if (next.length < MIN_LENGTH) return setError(`New password must be at least ${MIN_LENGTH} characters.`)
    if (next !== confirm) return setError('The new passwords do not match.')
    setBusy(true)
    try {
      await api.changePassword(current, next)
      setDone(true)
      setCurrent('')
      setNext('')
      setConfirm('')
    } catch (err) {
      setError(messageFor(err))
      setCurrent('')
    } finally {
      setBusy(false)
    }
  }

  const input = 'mt-1 w-full rounded border border-slate-300 px-3 py-2'
  return (
    <section className="max-w-lg">
      <h1 className="text-xl font-semibold">Account</h1>
      <h2 className="mt-6 font-medium">Change password</h2>
      <form onSubmit={onSubmit} className="mt-3 space-y-4 rounded-lg border border-slate-200 bg-white p-6">
        {error && (
          <p role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
            {error}
          </p>
        )}
        {done && (
          <p role="status" className="rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">
            Password changed. You’ve been signed out on your other devices.
          </p>
        )}
        <div>
          <label htmlFor="current-password" className="block text-sm font-medium">Current password</label>
          <input id="current-password" type="password" autoComplete="current-password" required value={current}
            onChange={(e) => setCurrent(e.target.value)} className={input} />
        </div>
        <div>
          <label htmlFor="new-password" className="block text-sm font-medium">New password</label>
          <input id="new-password" type="password" autoComplete="new-password" required value={next}
            onChange={(e) => setNext(e.target.value)} className={input} />
          <p className="mt-1 text-xs text-slate-500">At least {MIN_LENGTH} characters.</p>
        </div>
        <div>
          <label htmlFor="confirm-password" className="block text-sm font-medium">Confirm new password</label>
          <input id="confirm-password" type="password" autoComplete="new-password" required value={confirm}
            onChange={(e) => setConfirm(e.target.value)} className={input} />
        </div>
        <button type="submit" disabled={busy}
          className="rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">
          {busy ? 'Saving…' : 'Change password'}
        </button>
      </form>
      <FirmSettingsCard />
    </section>
  )
}
