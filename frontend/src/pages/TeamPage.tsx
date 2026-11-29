import { useEffect, useState, type FormEvent } from 'react'
import { useAuth } from '../auth/AuthContext'
import { ApiError, api } from '../lib/api'
import type { Role, UserDetail } from '../lib/types'

interface Result {
  key: number
  users?: UserDetail[]
  error?: string
}

function messageFor(error: unknown): string {
  if (error instanceof ApiError) return error.message
  return 'Can’t reach the server. Check your connection and try again.'
}

function formatLastSignIn(value: string | null): string {
  return value ? new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : 'Never'
}

const inputClass = 'mt-1 w-full rounded border border-slate-300 px-3 py-2'

export function TeamPage() {
  const { state } = useAuth()
  const myId = state.status === 'authenticated' ? state.user.id : null

  const [reloadKey, setReloadKey] = useState(0)
  const [result, setResult] = useState<Result | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [resetFor, setResetFor] = useState<string | null>(null)
  const [resetPassword, setResetPassword] = useState('')

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('staff')
  const [password, setPassword] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    api
      .listUsers(controller.signal)
      .then((users) => {
        if (!controller.signal.aborted) setResult({ key: reloadKey, users })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setResult({ key: reloadKey, error: messageFor(error) })
      })
    return () => controller.abort()
  }, [reloadKey])

  /** Runs one mutation: shows the server's message on failure and refreshes the list either way. */
  async function run(action: () => Promise<string | void>) {
    setBusy(true)
    setNotice(null)
    setActionError(null)
    try {
      const message = await action()
      if (message) setNotice(message)
    } catch (error) {
      setActionError(messageFor(error))
    } finally {
      setBusy(false)
      setReloadKey((n) => n + 1) // always resync with the server's truth
    }
  }

  function onAdd(event: FormEvent) {
    event.preventDefault()
    void run(async () => {
      try {
        await api.createUser({ email, full_name: name, role, password })
      } catch (error) {
        setPassword('') // never keep a rejected password in the form
        throw error
      }
      setName('')
      setEmail('')
      setRole('staff')
      setPassword('')
      return `Added ${name}. Share their temporary password securely; they can change it under Account.`
    })
  }

  function onReset(event: FormEvent, user: UserDetail) {
    event.preventDefault()
    void run(async () => {
      await api.resetUserPassword(user.id, resetPassword)
      setResetFor(null)
      setResetPassword('')
      return `Password reset for ${user.full_name}. They’ve been signed out everywhere.`
    })
  }

  const loading = result?.key !== reloadKey
  const users = result?.users

  return (
    <section>
      <h1 className="text-xl font-semibold">Team</h1>

      {notice && (
        <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">
          {notice}
        </p>
      )}
      {actionError && (
        <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          {actionError}
        </p>
      )}

      <div className="mt-4 rounded-lg border border-slate-200 bg-white" aria-busy={loading}>
        {result?.error && result.key === reloadKey ? (
          <div role="alert" className="p-6 text-center">
            <p className="text-red-800">Couldn’t load the team: {result.error}</p>
            <button onClick={() => setReloadKey((n) => n + 1)} className="mt-3 rounded bg-blue-700 px-4 py-2 text-white hover:bg-blue-800">
              Try again
            </button>
          </div>
        ) : !users ? (
          <p role="status" className="p-6 text-slate-600">Loading team…</p>
        ) : (
          <table className={`w-full text-left text-sm ${loading ? 'opacity-60' : ''}`}>
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">Name</th>
                <th scope="col" className="px-4 py-2 font-medium">Email</th>
                <th scope="col" className="px-4 py-2 font-medium">Role</th>
                <th scope="col" className="px-4 py-2 font-medium">Status</th>
                <th scope="col" className="px-4 py-2 font-medium">Last sign-in</th>
                <th scope="col" className="px-4 py-2 font-medium"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => {
                const isMe = user.id === myId
                return (
                  <tr key={user.id} className="border-b border-slate-100 align-top last:border-0">
                    <td className="px-4 py-2 font-medium">
                      {user.full_name}
                      {isMe && <span className="ml-2 text-xs font-normal text-slate-500">(you)</span>}
                    </td>
                    <td className="px-4 py-2">{user.email}</td>
                    <td className="px-4 py-2">
                      <select
                        aria-label={`Role for ${user.full_name}`}
                        value={user.role}
                        disabled={busy}
                        onChange={(e) => void run(async () => { await api.updateUser(user.id, { role: e.target.value as Role }) })}
                        className="rounded border border-slate-300 px-2 py-1"
                      >
                        <option value="staff">Staff</option>
                        <option value="admin">Admin</option>
                      </select>
                    </td>
                    <td className="px-4 py-2">
                      <span className={`rounded px-1.5 py-0.5 text-xs ${user.is_active ? 'bg-green-100 text-green-800' : 'bg-slate-200 text-slate-700'}`}>
                        {user.is_active ? 'Active' : 'Inactive'}
                      </span>
                    </td>
                    <td className="px-4 py-2">{formatLastSignIn(user.last_login_at)}</td>
                    <td className="px-4 py-2">
                      <div className="flex flex-wrap gap-2">
                        <button
                          disabled={busy || (isMe && user.is_active)}
                          title={isMe ? 'You cannot deactivate your own account' : undefined}
                          onClick={() => void run(async () => { await api.updateUser(user.id, { is_active: !user.is_active }) })}
                          className="rounded border border-slate-300 px-2 py-1 enabled:hover:bg-slate-50 disabled:opacity-50"
                        >
                          {user.is_active ? 'Deactivate' : 'Reactivate'}
                        </button>
                        {!isMe && (
                          <button
                            disabled={busy}
                            onClick={() => { setResetFor(resetFor === user.id ? null : user.id); setResetPassword('') }}
                            className="rounded border border-slate-300 px-2 py-1 enabled:hover:bg-slate-50 disabled:opacity-50"
                          >
                            Reset password
                          </button>
                        )}
                      </div>
                      {resetFor === user.id && (
                        <form onSubmit={(e) => onReset(e, user)} className="mt-2 flex flex-wrap items-end gap-2">
                          <div>
                            <label htmlFor={`reset-${user.id}`} className="block text-xs font-medium">
                              New password for {user.full_name}
                            </label>
                            <input id={`reset-${user.id}`} type="password" autoComplete="new-password" required value={resetPassword}
                              onChange={(e) => setResetPassword(e.target.value)} className="mt-1 rounded border border-slate-300 px-2 py-1" />
                          </div>
                          <button type="submit" disabled={busy} className="rounded bg-blue-700 px-3 py-1 text-white hover:bg-blue-800 disabled:opacity-60">Save</button>
                          <button type="button" onClick={() => setResetFor(null)} className="rounded border border-slate-300 px-3 py-1">Cancel</button>
                        </form>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>

      <h2 className="mt-8 font-medium">Add a team member</h2>
      <form onSubmit={onAdd} className="mt-3 grid max-w-2xl gap-4 rounded-lg border border-slate-200 bg-white p-6 sm:grid-cols-2">
        <div>
          <label htmlFor="new-name" className="block text-sm font-medium">Full name</label>
          <input id="new-name" required value={name} onChange={(e) => setName(e.target.value)} className={inputClass} />
        </div>
        <div>
          <label htmlFor="new-email" className="block text-sm font-medium">Email</label>
          <input id="new-email" type="email" autoComplete="off" required value={email} onChange={(e) => setEmail(e.target.value)} className={inputClass} />
        </div>
        <div>
          <label htmlFor="new-role" className="block text-sm font-medium">Role</label>
          <select id="new-role" value={role} onChange={(e) => setRole(e.target.value as Role)} className={inputClass}>
            <option value="staff">Staff</option>
            <option value="admin">Admin</option>
          </select>
        </div>
        <div>
          <label htmlFor="new-temp-password" className="block text-sm font-medium">Temporary password</label>
          <input id="new-temp-password" type="password" autoComplete="new-password" required value={password}
            onChange={(e) => setPassword(e.target.value)} className={inputClass} />
          <p className="mt-1 text-xs text-slate-500">At least 12 characters. Share it securely.</p>
        </div>
        <div className="sm:col-span-2">
          <button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">
            Add team member
          </button>
        </div>
      </form>
    </section>
  )
}
