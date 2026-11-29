import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import type { Client, ClientInput, ClientType, ComplianceType, ComplianceTypeBrief, UserDetail } from '../lib/types'

export const TYPE_OPTIONS: { value: ClientType; label: string }[] = [
  { value: 'individual', label: 'Individual' },
  { value: 'huf', label: 'HUF' },
  { value: 'proprietorship', label: 'Proprietorship' },
  { value: 'partnership', label: 'Partnership' },
  { value: 'llp', label: 'LLP' },
  { value: 'company', label: 'Company' },
  { value: 'trust', label: 'Trust' },
  { value: 'other', label: 'Other' },
]

const blankToNull = (value: string): string | null => (value.trim() === '' ? null : value.trim())

function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Can’t reach the server. Check your connection and try again.'
}

const inputClass = 'mt-1 w-full rounded border border-slate-300 px-3 py-2 disabled:bg-slate-100 disabled:text-slate-500'

interface FormProps {
  client: Client | null
  users: UserDetail[]
  // The confirmation message lives in the parent page: after a save the form is remounted with
  // fresh values, which would otherwise wipe the "Saved." message the moment it appears.
  notice: string | null
  onNotice: (message: string | null) => void
  onChanged: () => void
}

function ClientForm({ client, users, notice, onNotice, onChanged }: FormProps) {
  const navigate = useNavigate()
  const archived = client?.archived_at != null

  const [name, setName] = useState(client?.name ?? '')
  const [type, setType] = useState<ClientType | ''>(client?.client_type ?? '')
  const [email, setEmail] = useState(client?.email ?? '')
  const [phone, setPhone] = useState(client?.phone ?? '')
  const [notes, setNotes] = useState(client?.notes ?? '')
  const [assignee, setAssignee] = useState(client?.assigned_user_id ?? '')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Active users are assignable; keep a currently assigned inactive user visible so the select is truthful.
  const assignable = users.filter((u) => u.is_active || u.id === client?.assigned_user_id)

  async function guarded(action: () => Promise<void>) {
    setError(null)
    onNotice(null)
    setBusy(true)
    try {
      await action()
    } catch (err) {
      setError(messageFor(err))
    } finally {
      setBusy(false)
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (type === '') return setError('Choose a client type.')
    const values: ClientInput = {
      name: name.trim(),
      client_type: type,
      email: blankToNull(email),
      phone: blankToNull(phone),
      notes: blankToNull(notes),
      assigned_user_id: assignee || null,
    }
    void guarded(async () => {
      if (!client) {
        await api.createClient(values)
        navigate('/clients', { state: { notice: `Added ${values.name}.` } })
        return
      }
      // Send only what changed, so an edit never overwrites someone else's concurrent change to other fields.
      const changes: Partial<ClientInput> = {}
      for (const key of Object.keys(values) as (keyof ClientInput)[]) {
        if (values[key] !== client[key]) (changes as Record<string, unknown>)[key] = values[key]
      }
      if (Object.keys(changes).length === 0) {
        onNotice('No changes to save.')
        return
      }
      await api.updateClient(client.id, changes)
      onNotice('Saved.')
      onChanged()
    })
  }

  return (
    <section className="max-w-2xl">
      <p className="text-sm">
        <Link to="/clients" className="text-blue-700 underline">← Clients</Link>
      </p>
      <h1 className="mt-2 text-xl font-semibold">{client ? client.name : 'Add client'}</h1>

      {archived && (
        <div role="status" className="mt-4 flex items-center justify-between rounded border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <span>This client is archived. Restore it to make changes.</span>
          <button
            disabled={busy}
            onClick={() => void guarded(async () => { await api.restoreClient(client.id); onChanged() })}
            className="rounded border border-amber-400 bg-white px-3 py-1 hover:bg-amber-100 disabled:opacity-60"
          >
            Restore
          </button>
        </div>
      )}
      {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {notice && <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">{notice}</p>}

      <form onSubmit={onSubmit} className="mt-4 grid gap-4 rounded-lg border border-slate-200 bg-white p-6 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <label htmlFor="client-name" className="block text-sm font-medium">Name</label>
          <input id="client-name" required maxLength={200} disabled={archived} value={name}
            onChange={(e) => setName(e.target.value)} className={inputClass} />
        </div>
        <div>
          <label htmlFor="client-type" className="block text-sm font-medium">Type</label>
          <select id="client-type" required disabled={archived} value={type}
            onChange={(e) => setType(e.target.value as ClientType)} className={inputClass}>
            <option value="" disabled>Select…</option>
            {TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="client-assignee" className="block text-sm font-medium">Assigned to</label>
          <select id="client-assignee" disabled={archived} value={assignee}
            onChange={(e) => setAssignee(e.target.value)} className={inputClass}>
            <option value="">Unassigned</option>
            {assignable.map((u) => (
              <option key={u.id} value={u.id}>{u.full_name}{u.is_active ? '' : ' (inactive)'}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="client-email" className="block text-sm font-medium">Email</label>
          <input id="client-email" type="email" disabled={archived} value={email}
            onChange={(e) => setEmail(e.target.value)} className={inputClass} />
        </div>
        <div>
          <label htmlFor="client-phone" className="block text-sm font-medium">Phone</label>
          <input id="client-phone" type="tel" disabled={archived} value={phone}
            onChange={(e) => setPhone(e.target.value)} className={inputClass} />
        </div>
        <div className="sm:col-span-2">
          <label htmlFor="client-notes" className="block text-sm font-medium">Notes</label>
          <textarea id="client-notes" rows={4} maxLength={5000} disabled={archived} value={notes}
            onChange={(e) => setNotes(e.target.value)} className={inputClass} />
        </div>
        <div className="flex items-center justify-between sm:col-span-2">
          {!archived ? (
            <button type="submit" disabled={busy}
              className="rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">
              {client ? 'Save changes' : 'Add client'}
            </button>
          ) : <span />}
          {client && !archived && (
            <button type="button" disabled={busy}
              onClick={() => void guarded(async () => { await api.archiveClient(client.id); onChanged() })}
              className="rounded border border-slate-300 px-4 py-2 hover:bg-slate-50 disabled:opacity-60">
              Archive client
            </button>
          )}
        </div>
      </form>
    {client && !archived && <ClientCompliancePanel clientId={client.id} />}
    </section>
  )
}

interface PanelFormProps {
  clientId: string
  catalog: ComplianceType[]
  applied: ComplianceTypeBrief[]
  onSaved: () => void
  onNotice: (message: string | null) => void
}

function CompliancePanelForm({ clientId, catalog, applied, onSaved, onNotice }: PanelFormProps) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set(applied.map((t) => t.id)))
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Active types are choosable. A type that is already applied but has since been deactivated stays
  // visible (so it can be removed) instead of silently disappearing.
  const appliedIds = new Set(applied.map((t) => t.id))
  const options = [
    ...catalog.filter((t) => t.is_active || appliedIds.has(t.id)),
    ...applied.filter((t) => !catalog.some((c) => c.id === t.id)),
  ]

  async function save() {
    setError(null)
    onNotice(null)
    setBusy(true)
    try {
      await api.setClientComplianceTypes(clientId, [...selected])
      onNotice('Compliance types saved.')
      onSaved()
    } catch (err) {
      setError(messageFor(err))
    } finally {
      setBusy(false)
    }
  }

  if (options.length === 0) {
    return (
      <p className="text-sm text-slate-600">
        No compliance types have been set up yet. An administrator can add them under{' '}
        <Link to="/compliance" className="text-blue-700 underline">Compliance types</Link>.
      </p>
    )
  }
  return (
    <>
      {error && <p role="alert" className="mb-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      <fieldset>
        <legend className="sr-only">Compliance types that apply to this client</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {options.map((t) => (
            <label key={t.id} className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={selected.has(t.id)}
                onChange={(e) =>
                  setSelected((prev) => {
                    const next = new Set(prev)
                    if (e.target.checked) next.add(t.id)
                    else next.delete(t.id)
                    return next
                  })
                }
              />
              {t.name}
              {!t.is_active && <span className="text-xs text-slate-500">(inactive)</span>}
              {t.is_demo && <span className="rounded bg-amber-100 px-1 text-xs text-amber-900">Demo</span>}
            </label>
          ))}
        </div>
      </fieldset>
      <button type="button" disabled={busy} onClick={() => void save()}
        className="mt-4 rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60">
        Save compliance types
      </button>
    </>
  )
}

function ClientCompliancePanel({ clientId }: { clientId: string }) {
  const [version, setVersion] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const catalog = useAsync((signal) => api.listComplianceTypes(true, signal), 'catalog', version)
  const applied = useAsync((signal) => api.getClientComplianceTypes(clientId, signal), clientId, version)

  return (
    <section className="mt-6 max-w-2xl rounded-lg border border-slate-200 bg-white p-6" aria-labelledby="client-compliance-heading">
      <h2 id="client-compliance-heading" className="font-medium">Compliance types for this client</h2>
      {notice && <p role="status" className="mt-3 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">{notice}</p>}
      <div className="mt-3">
        {catalog.status === 'error' || applied.status === 'error' ? (
          <p role="alert" className="text-sm text-red-800">
            Couldn’t load compliance types: {messageFor(catalog.status === 'error' ? catalog.error : applied.status === 'error' ? applied.error : null)}
          </p>
        ) : catalog.status === 'loading' || applied.status === 'loading' ? (
          <p role="status" className="text-sm text-slate-600">Loading…</p>
        ) : (
          <CompliancePanelForm
            key={applied.data.map((t) => t.id).sort().join(',')}
            clientId={clientId}
            catalog={catalog.data}
            applied={applied.data}
            onNotice={setNotice}
            onSaved={() => setVersion((v) => v + 1)}
          />
        )}
      </div>
    </section>
  )
}

export function ClientFormPage() {
  const { id } = useParams()
  const [version, setVersion] = useState(0)
  const [notice, setNotice] = useState<string | null>(null)
  const users = useAsync((signal) => api.listUsers(signal), 'users')
  const client = useAsync<Client | null>(
    (signal) => (id ? api.getClient(id, signal) : Promise.resolve(null)),
    id ?? 'new',
    version,
  )

  if (client.status === 'error') {
    const notFound = client.error instanceof ApiError && client.error.status === 404
    return (
      <div role="alert" className="mx-auto mt-16 max-w-md rounded-lg border border-slate-200 bg-white p-6 text-center">
        <p className="font-medium">{notFound ? 'Client not found' : `Couldn’t load this client: ${messageFor(client.error)}`}</p>
        <Link to="/clients" className="mt-4 inline-block text-blue-700 underline">Back to clients</Link>
      </div>
    )
  }
  if (users.status === 'error') {
    return <p role="alert" className="text-red-800">Couldn’t load the team: {messageFor(users.error)}</p>
  }
  if (client.status === 'loading' || users.status === 'loading') {
    return <p role="status" className="text-slate-600">Loading…</p>
  }
  return (
    <ClientForm
      key={client.data?.updated_at ?? 'new'} // remount with fresh values after every save, archive or restore
      client={client.data}
      users={users.data}
      notice={notice}
      onNotice={setNotice}
      onChanged={() => setVersion((v) => v + 1)}
    />
  )
}
