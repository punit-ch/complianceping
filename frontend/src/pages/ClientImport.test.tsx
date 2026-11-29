import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { ImportResult } from '../lib/types'
import { SESSION, json, mockFetch } from '../test/mockFetch'
import { renderApp } from '../test/render'

const result = (over: Partial<ImportResult> = {}): ImportResult => ({
  dry_run: true, committed: false, total_rows: 3, importable_rows: 3, duplicate_rows: 0, error_rows: 0,
  imported: 0, issues: [], issues_truncated: false, warnings: [], ...over,
})
const csvFile = (text: string, name = 'clients.csv') => new File([text], name, { type: 'text/csv' })
const base = { 'GET /api/auth/me': () => json(200, SESSION) }

async function choose(user: ReturnType<typeof userEvent.setup>, file: File) {
  await user.upload(await screen.findByLabelText('CSV file'), file)
}

describe('import: check, review, confirm', () => {
  it('checks first (dry run), then imports only after an explicit second click', async () => {
    const user = userEvent.setup()
    const { calls } = mockFetch({
      ...base,
      'POST /api/clients/import': (call) =>
        json(200, (call.body as { dry_run: boolean }).dry_run
          ? result()
          : result({ dry_run: false, committed: true, imported: 3 })),
    })
    renderApp('/clients/import')
    await choose(user, csvFile('Name,Type\nA,llp\n'))
    expect(calls.some((c) => c.method === 'POST')).toBe(false) // choosing a file sends nothing

    await user.click(screen.getByRole('button', { name: 'Check file' }))
    const importButton = await screen.findByRole('button', { name: 'Import 3 clients' })
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ csv_text: 'Name,Type\nA,llp\n', dry_run: true })

    await user.click(importButton)
    expect(await screen.findByRole('status')).toHaveTextContent('Imported 3 clients')
    const posts = calls.filter((c) => c.method === 'POST')
    expect(posts[1]!.body).toEqual({ csv_text: 'Name,Type\nA,llp\n', dry_run: false })
    expect(posts[1]!.headers.get('X-CSRF-Token')).toBe(SESSION.csrf_token)
    expect(screen.queryByRole('button', { name: /^Import \d/ })).not.toBeInTheDocument() // no second import
  })

  it('lists errors with row numbers, offers no import button, and says nothing was imported', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...base,
      'POST /api/clients/import': () =>
        json(200, result({
          total_rows: 3, importable_rows: 1, error_rows: 2,
          issues: [
            { row: 3, kind: 'error', column: 'Email', message: 'Enter a valid email address' },
            { row: 7, kind: 'error', column: 'Type', message: 'Unknown client type “x”.' },
          ],
        })),
    })
    renderApp('/clients/import')
    await choose(user, csvFile('x'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))

    const row3 = (await screen.findByText('Enter a valid email address')).closest('tr')!
    expect(within(row3).getByText('3')).toBeInTheDocument()
    expect(within(row3).getByText('Email')).toBeInTheDocument()
    expect(screen.getByText('Unknown client type “x”.').closest('tr')).toHaveTextContent('7')
    expect(screen.queryByRole('button', { name: /^Import \d/ })).not.toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Nothing has been imported')
  })

  it('shows duplicates as skipped (still importable) and surfaces warnings', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...base,
      'POST /api/clients/import': () =>
        json(200, result({
          total_rows: 3, importable_rows: 2, duplicate_rows: 1,
          issues: [{ row: 2, kind: 'duplicate', column: 'Email', message: 'A client with email a@b.co already exists. Row skipped.' }],
          warnings: ['Ignored columns (not stored by CompliancePing): PAN, GSTIN.'],
        })),
    })
    renderApp('/clients/import')
    await choose(user, csvFile('x'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    expect(await screen.findByText(/Ignored columns/)).toHaveTextContent('PAN, GSTIN')
    expect(screen.getByText('Duplicate')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Import 2 clients' })).toBeEnabled()
  })

  it('offers no import when everything in the file already exists', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base, 'POST /api/clients/import': () => json(200, result({ importable_rows: 0, duplicate_rows: 3 })) })
    renderApp('/clients/import')
    await choose(user, csvFile('x'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    expect(await screen.findByText('There is nothing new to import.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Import \d/ })).not.toBeInTheDocument()
  })

  it('shows a whole-file problem from the server as a clear message and no results', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base, 'POST /api/clients/import': () => json(422, { detail: 'Missing required column(s): Type.' }) })
    renderApp('/clients/import')
    await choose(user, csvFile('Name\nA\n'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Missing required column(s): Type.')
    expect(screen.queryByText('Check results')).not.toBeInTheDocument()
  })

  it('discards the previous check when a different file is chosen, so a stale check can never be imported', async () => {
    const user = userEvent.setup()
    mockFetch({ ...base, 'POST /api/clients/import': () => json(200, result()) })
    renderApp('/clients/import')
    await choose(user, csvFile('Name,Type\nA,llp\n', 'first.csv'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    await screen.findByRole('button', { name: 'Import 3 clients' })

    await choose(user, csvFile('Name,Type\nB,llp\n', 'second.csv'))
    expect(screen.queryByRole('button', { name: /^Import \d/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Check results')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Check file' })).toBeEnabled()
  })

  it('refuses an oversized file in the browser without sending anything', async () => {
    const user = userEvent.setup({ applyAccept: false })
    const { calls } = mockFetch(base)
    renderApp('/clients/import')
    const big = new File(['x'], 'big.csv', { type: 'text/csv' })
    Object.defineProperty(big, 'size', { value: 2_000_001 })
    await choose(user, big)
    expect(await screen.findByRole('alert')).toHaveTextContent('too large')
    expect(screen.getByRole('button', { name: 'Check file' })).toBeDisabled()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('needs a file before it will check anything', async () => {
    mockFetch(base)
    renderApp('/clients/import')
    expect(await screen.findByRole('button', { name: 'Check file' })).toBeDisabled()
  })

  it('tells the user when the list of problems was cut off', async () => {
    const user = userEvent.setup()
    mockFetch({
      ...base,
      'POST /api/clients/import': () =>
        json(200, result({ error_rows: 300, importable_rows: 0, issues_truncated: true,
          issues: [{ row: 2, kind: 'error', column: 'Type', message: 'bad' }] })),
    })
    renderApp('/clients/import')
    await choose(user, csvFile('x'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    expect(await screen.findByText(/Only the first 1 problems are shown/)).toBeInTheDocument()
  })

  it('links to the downloadable template', async () => {
    mockFetch(base)
    renderApp('/clients/import')
    expect(await screen.findByRole('link', { name: 'Download a template' })).toHaveAttribute('href', '/api/clients/import/template')
  })

  it('does not lose the chosen file when a check fails with a server error, so the user can retry', async () => {
    const user = userEvent.setup()
    let fail = true
    mockFetch({ ...base, 'POST /api/clients/import': () => (fail ? json(500, { detail: 'boom' }) : json(200, result())) })
    renderApp('/clients/import')
    await choose(user, csvFile('Name,Type\nA,llp\n'))
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    fail = false
    await user.click(screen.getByRole('button', { name: 'Check file' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Import 3 clients' })).toBeInTheDocument())
  })
})
