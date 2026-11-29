import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { api } from '../lib/api'
import { useDebouncedValue } from '../lib/hooks'
import type { Client, ClientStatusFilter, ClientType, Page } from '../lib/types'

const PAGE_SIZE = 25

const TYPE_LABELS: Record<ClientType, string> = {
  individual: 'Individual',
  huf: 'HUF',
  proprietorship: 'Proprietorship',
  partnership: 'Partnership',
  llp: 'LLP',
  company: 'Company',
  trust: 'Trust',
  other: 'Other',
}

interface Result {
  key: string
  data?: Page<Client>
  error?: string
}

export function ClientsPage() {
  const notice = (useLocation().state as { notice?: string } | null)?.notice
  const [searchInput, setSearchInput] = useState('')
  const [status, setStatus] = useState<ClientStatusFilter>('active')
  const [reloadKey, setReloadKey] = useState(0)
  const search = useDebouncedValue(searchInput, 300)

  // A page number only means something for the search/status it was chosen under. Storing them
  // together makes the effective page fall back to 1 the moment either changes, with no extra
  // request for "page 1 of the old search" while the user is still typing.
  const [pageChoice, setPageChoice] = useState({ search: '', status: 'active' as ClientStatusFilter, page: 1 })
  const page = pageChoice.search === search && pageChoice.status === status ? pageChoice.page : 1
  const goToPage = (next: number) => setPageChoice({ search, status, page: next })

  // Results are tagged with the request they belong to, so "loading" is simply "the latest
  // result is for an older request". No synchronous state updates inside the effect.
  const key = `${search}|${status}|${page}|${reloadKey}`
  const [result, setResult] = useState<Result | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    api
      .listClients({ search, status, page, pageSize: PAGE_SIZE }, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResult({ key, data }) // a superseded request must not overwrite a newer one
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setResult({ key, error: error instanceof Error ? error.message : 'Could not load clients' })
      })
    return () => controller.abort()
  }, [key, search, status, page])

  const loading = result?.key !== key
  const data = result?.data
  const filtersActive = searchInput.trim() !== '' || status !== 'active'
  const totalPages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  return (
    <section>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Clients</h1>
        <div className="flex gap-2">
          <Link to="/clients/import" className="rounded border border-slate-300 bg-white px-3 py-2 text-sm hover:bg-slate-50">
            Import CSV
          </Link>
          <Link to="/clients/new" className="rounded bg-blue-700 px-3 py-2 text-sm font-medium text-white hover:bg-blue-800">
            Add client
          </Link>
        </div>
      </div>
      {notice && (
        <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-800">
          {notice}
        </p>
      )}

      <div className="mt-4 flex flex-wrap items-end gap-4">
        <div>
          <label htmlFor="client-search" className="block text-sm font-medium">
            Search
          </label>
          <input
            id="client-search"
            type="search"
            placeholder="Name, email or phone"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            className="mt-1 w-72 rounded border border-slate-300 px-3 py-2"
          />
        </div>
        <div>
          <label htmlFor="client-status" className="block text-sm font-medium">
            Show
          </label>
          <select
            id="client-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as ClientStatusFilter)}
            className="mt-1 rounded border border-slate-300 px-3 py-2"
          >
            <option value="active">Active clients</option>
            <option value="archived">Archived clients</option>
            <option value="all">All clients</option>
          </select>
        </div>
      </div>

      <div className="mt-4 rounded-lg border border-slate-200 bg-white" aria-busy={loading}>
        {result?.error && result.key === key ? (
          <div role="alert" className="p-6 text-center">
            <p className="text-red-800">Couldn’t load clients: {result.error}</p>
            <button
              onClick={() => setReloadKey((n) => n + 1)}
              className="mt-3 rounded bg-blue-700 px-4 py-2 text-white hover:bg-blue-800"
            >
              Try again
            </button>
          </div>
        ) : loading && !data ? (
          <p role="status" className="p-6 text-slate-600">
            Loading clients…
          </p>
        ) : data && data.items.length === 0 ? (
          <p className="p-6 text-center text-slate-600">
            {filtersActive ? 'No clients match your filters.' : 'No clients yet. Add one, or import a CSV.'}
          </p>
        ) : data ? (
          <div className={loading ? 'opacity-60' : undefined}>
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <tr>
                  <th scope="col" className="px-4 py-2 font-medium">Name</th>
                  <th scope="col" className="px-4 py-2 font-medium">Type</th>
                  <th scope="col" className="px-4 py-2 font-medium">Email</th>
                  <th scope="col" className="px-4 py-2 font-medium">Phone</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((client) => (
                  <tr key={client.id} className="border-b border-slate-100 last:border-0">
                    <td className="px-4 py-2 font-medium">
                      <Link to={`/clients/${client.id}`} className="text-blue-800 hover:underline">
                        {client.name}
                      </Link>
                      {client.archived_at && (
                        <span className="ml-2 rounded bg-slate-200 px-1.5 py-0.5 text-xs font-normal text-slate-700">
                          Archived
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2">{TYPE_LABELS[client.client_type]}</td>
                    <td className="px-4 py-2">{client.email ?? '—'}</td>
                    <td className="px-4 py-2">{client.phone ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <nav aria-label="Pagination" className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-sm">
              <span>
                {data.total} {data.total === 1 ? 'client' : 'clients'} · page {data.page} of {totalPages}
              </span>
              <span className="flex gap-2">
                <button
                  onClick={() => goToPage(page - 1)}
                  disabled={page <= 1}
                  className="rounded border border-slate-300 px-3 py-1 enabled:hover:bg-slate-50 disabled:opacity-50"
                >
                  Previous
                </button>
                <button
                  onClick={() => goToPage(page + 1)}
                  disabled={page >= totalPages}
                  className="rounded border border-slate-300 px-3 py-1 enabled:hover:bg-slate-50 disabled:opacity-50"
                >
                  Next
                </button>
              </span>
            </nav>
          </div>
        ) : null}
      </div>
    </section>
  )
}
