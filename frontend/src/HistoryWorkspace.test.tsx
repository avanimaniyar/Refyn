
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import type { Dataset } from './api/imports'
import type { Preview } from './api/transformations'
import { TransformationReview } from './TransformationReview'

const original = { id: 'first', number: 'V01', parent_version_id: null, created_at: '2026-12-06T00:00:00Z', row_count: 3, column_count: 1 }
const current = { ...original, id: 'second', number: 'V02', parent_version_id: 'first', row_count: 2 }
const dataset: Dataset = {
  id: 'data', initial_version_id: original.id, original_version: original, active_version: current,
  history_revision: 1, can_undo: true, can_redo: false,
  expires_at: '', filename: 'history.csv', row_count: 3, column_count: 1, size_bytes: 42, format: 'csv',
  options: { delimiter: ',', encoding: 'utf-8-sig', sheet: null, header_row: 1 }, columns: [], warnings: [],
}
const changes = { before: { rows: 3, columns: 1 }, after: { rows: 2, columns: 1 }, removed_rows: 1 }
const versionPath = '/api/v1/datasets/data/history'
function setup(respond: (path: string, init?: RequestInit) => Response | Promise<Response>) {
  const fetcher = vi.fn((url: string, init?: RequestInit) => Promise.resolve(
    url.endsWith('/sessions/current') ? Response.json({ status: 'active', dataset, session: null })
      : url.startsWith('/api/v1/transformations/preview?') ? Response.json(null) : respond(url, init),
  ))
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/history']}><App /></MemoryRouter>)
  return fetcher
}
const sidebar = () => within(screen.getByRole('complementary', { hidden: true }))
const history = () => Response.json({ dataset, versions: [original, current] })

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('global undo waits for explicit discard confirmation and loads the authoritative version', async () => {
  const updated = { ...dataset, history_revision: 2, active_version: original, can_undo: false, can_redo: true }
  let undoCount = 0
  const fetcher = setup((url, init) => {
    if (url === versionPath) return Response.json({ dataset: undoCount === 3 ? updated : dataset, versions: [original, current] })
    if (url.endsWith('/undo')) {
      undoCount++
      const body = JSON.parse(String(init?.body))
      expect(body).toMatchObject({ dataset_id: 'data', version_id: 'second', history_revision: 1 })
      if (body.discard_preview_id !== 'candidate') return Response.json({ error: {
        code: 'PENDING_PREVIEW', message: 'Discard the pending preview.', details: { preview_id: 'candidate' },
      } }, { status: 409 })
      return Response.json(updated)
    }
    return Response.json({ operation: 'import', version: original, parameters: {}, transformation: null })
  })
  await screen.findByRole('tab', { name: 'Version history' })
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  const dialog = await screen.findByRole('dialog', { name: 'Discard pending preview?' })
  expect(sidebar().getByText('V02')).toBeTruthy()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Keep preview' }))
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith('/undo'))).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Discard preview and undo' }))
  expect(await screen.findByText('V01 is now active.')).toBeTruthy()
  expect(sidebar().getByText('V01')).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Undo' }).disabled).toBe(true)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Redo' }).disabled).toBe(false)
})

test('selects and inspects a version without activation, then defaults comparison to original and current', async () => {
  const metrics = { missing_cells: 1, missing_like: 0, duplicate_excess: 0, score: null, dimensions: [], confirmed_issues: 1 }
  const fetcher = setup(url => {
    if (url === versionPath) return history()
    if (url.includes('/comparison?')) return Response.json({
      before: { ...metrics, version: original }, after: { ...metrics, version: current },
      changes, examples: [], coverage_changed: true, score_difference: null,
    })
    if (url.endsWith('/rows?page=1')) return Response.json({ columns: [], total_rows: 0, rows: [] })
    return Response.json(url.endsWith('/first') ? { version: original, operation: 'import', parameters: {}, transformation: null } : {
      version: current, operation: 'rename_column', parameters: { new_name: 'Order date' },
      transformation: { name: 'Rename column', category: 'transform', targets: [], warnings: [], summary: {}, changes },
    })
  })
  expect(await screen.findByRole('button', { name: /V02 Active Rename column/ })).toBeTruthy()
  expect(screen.getByText('New name')).toBeTruthy()
  expect(screen.getByText('Exact operation parameters')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: /V01 Original Import dataset/ }))
  fireEvent.click(screen.getByRole('button', { name: 'Inspect snapshot' }))
  expect(await screen.findByText('This version has no rows.')).toBeTruthy()
  expect(sidebar().getByText('V02')).toBeTruthy()
  fireEvent.mouseDown(screen.getByRole('tab', { name: 'Compare versions' }), { button: 0 })
  expect(await screen.findByRole('table', { name: 'Dataset comparison' })).toBeTruthy()
  expect(screen.getByText('Score difference unavailable.')).toBeTruthy()
  expect(screen.getByText(/Applicable checks or their coverage differ/)).toBeTruthy()
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url.endsWith('before=first&after=second'))).toBe(true))
  expect(fetcher.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
})

test('requires branch approval separately for each reviewed candidate', () => {
  const apply = vi.fn()
  const before = {
    preview_id: 'first', operation: { id: 'drop_columns', name: 'Drop columns' }, base_version: { number: 'V02' },
    parameters: {}, warnings: [], changes, examples: [], expires_at: '2026-12-06T00:00:00Z',
    has_changes: true, redo_versions: 2,
  } as unknown as Preview
  const props = { columns: [], busy: false, matches: true, expired: false, apply, discard: vi.fn() }
  const { rerender } = render(<TransformationReview preview={before} {...props} />)
  const button = screen.getByRole<HTMLButtonElement>('button', { name: 'Apply operation' })
  expect(button.disabled).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: 'Discard 2 redoable versions when applying' }))
  fireEvent.click(button)
  expect(apply).toHaveBeenCalledWith(true)
  rerender(<TransformationReview preview={{ ...before, preview_id: 'second' }} {...props} />)
  expect(button.disabled).toBe(true)
})
