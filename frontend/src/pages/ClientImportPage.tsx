import { useState, type ChangeEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api } from '../lib/api'
import type { ImportResult } from '../lib/types'

const MAX_BYTES = 2_000_000

function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Can’t reach the server. Check your connection and try again.'
}

export function ClientImportPage() {
  const [csvText, setCsvText] = useState<string | null>(null)
  const [fileName, setFileName] = useState<string | null>(null)
  const [check, setCheck] = useState<ImportResult | null>(null) // result of the latest dry run
  const [done, setDone] = useState<ImportResult | null>(null) // result of a committed import
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    // A new file invalidates everything shown for the previous one: importing a stale check
    // result against a different file would be a data-loss-grade mistake.
    setCheck(null)
    setDone(null)
    setError(null)
    setCsvText(null)
    setFileName(null)
    const file = event.target.files?.[0]
    if (!file) return
    if (file.size > MAX_BYTES) {
      setError('That file is too large (maximum 2 MB). Split it into smaller files.')
      return
    }
    setCsvText(await file.text())
    setFileName(file.name)
  }

  async function run(dryRun: boolean) {
    if (csvText === null) return
    setBusy(true)
    setError(null)
    try {
      const result = await api.importClients(csvText, dryRun)
      if (dryRun) {
        setCheck(result)
      } else {
        setDone(result)
        setCheck(null)
        setCsvText(null)
        setFileName(null)
      }
    } catch (err) {
      setError(messageFor(err))
      setCheck(null)
    } finally {
      setBusy(false)
    }
  }

  const canImport = check !== null && check.error_rows === 0 && check.importable_rows > 0

  return (
    <section className="max-w-4xl">
      <p className="text-sm"><Link to="/clients" className="text-blue-700 underline">← Clients</Link></p>
      <h1 className="mt-2 text-xl font-semibold">Import clients from CSV</h1>
      <p className="mt-2 text-sm text-slate-600">
        Export your client list from Excel or Tally as CSV (UTF-8). Required columns: <strong>Name</strong> and <strong>Type</strong>.
        Optional: Email, Phone, Notes, Assigned To (a team member’s email). Other columns, such as PAN or GSTIN, are ignored.{' '}
        <a href="/api/clients/import/template" className="text-blue-700 underline">Download a template</a>.
      </p>

      {done && (
        <div role="status" className="mt-4 rounded border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900">
          Imported {done.imported} {done.imported === 1 ? 'client' : 'clients'}
          {done.duplicate_rows > 0 && ` (${done.duplicate_rows} skipped as duplicates)`}.{' '}
          <Link to="/clients" className="underline">View clients</Link>
        </div>
      )}
      {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

      <div className="mt-4 rounded-lg border border-slate-200 bg-white p-6">
        <label htmlFor="csv-file" className="block text-sm font-medium">CSV file</label>
        <input id="csv-file" type="file" accept=".csv,text/csv,.txt" onChange={(e) => void onFile(e)} className="mt-1 block text-sm" />
        <button
          disabled={busy || csvText === null}
          onClick={() => void run(true)}
          className="mt-4 rounded bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-60"
        >
          {busy && check === null ? 'Checking…' : 'Check file'}
        </button>
        {fileName && <span className="ml-3 text-sm text-slate-600">{fileName}</span>}
      </div>

      {check && (
        <div className="mt-6" aria-live="polite">
          <h2 className="font-medium">Check results</h2>
          <dl className="mt-2 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            <div className="rounded border border-slate-200 bg-white p-3"><dt className="text-slate-600">Rows in file</dt><dd className="text-lg font-semibold">{check.total_rows}</dd></div>
            <div className="rounded border border-slate-200 bg-white p-3"><dt className="text-slate-600">Ready to import</dt><dd className="text-lg font-semibold">{check.importable_rows}</dd></div>
            <div className="rounded border border-slate-200 bg-white p-3"><dt className="text-slate-600">Duplicates (skipped)</dt><dd className="text-lg font-semibold">{check.duplicate_rows}</dd></div>
            <div className="rounded border border-slate-200 bg-white p-3"><dt className="text-slate-600">Rows with errors</dt><dd className="text-lg font-semibold">{check.error_rows}</dd></div>
          </dl>

          {check.warnings.map((w) => (
            <p key={w} className="mt-3 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">{w}</p>
          ))}

          {check.issues.length > 0 && (
            <div className="mt-4 overflow-x-auto rounded-lg border border-slate-200 bg-white">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-2 font-medium">Row</th>
                    <th scope="col" className="px-4 py-2 font-medium">Column</th>
                    <th scope="col" className="px-4 py-2 font-medium">Problem</th>
                  </tr>
                </thead>
                <tbody>
                  {check.issues.map((issue, i) => (
                    <tr key={`${issue.row}-${i}`} className="border-b border-slate-100 last:border-0">
                      <td className="px-4 py-2">{issue.row}</td>
                      <td className="px-4 py-2">{issue.column ?? '—'}</td>
                      <td className="px-4 py-2">
                        <span className={`mr-2 rounded px-1.5 py-0.5 text-xs ${issue.kind === 'error' ? 'bg-red-100 text-red-800' : 'bg-slate-200 text-slate-700'}`}>
                          {issue.kind === 'error' ? 'Error' : 'Duplicate'}
                        </span>
                        {issue.message}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {check.issues_truncated && (
            <p className="mt-2 text-sm text-slate-600">Only the first {check.issues.length} problems are shown. Fix these and check the file again.</p>
          )}

          {check.error_rows > 0 ? (
            <p role="alert" className="mt-4 text-sm text-red-800">
              Fix the rows above in your file, then choose it again. Nothing has been imported.
            </p>
          ) : check.importable_rows === 0 ? (
            <p className="mt-4 text-sm text-slate-700">There is nothing new to import.</p>
          ) : null}

          {canImport && (
            <button
              disabled={busy}
              onClick={() => void run(false)}
              className="mt-4 rounded bg-green-700 px-4 py-2 font-medium text-white hover:bg-green-800 disabled:opacity-60"
            >
              {busy ? 'Importing…' : `Import ${check.importable_rows} ${check.importable_rows === 1 ? 'client' : 'clients'}`}
            </button>
          )}
        </div>
      )}
    </section>
  )
}
