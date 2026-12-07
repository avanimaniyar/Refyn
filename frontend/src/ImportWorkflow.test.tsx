import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import type { DatasetSummary, ImportOptions, Preview } from './api/imports'

const options: ImportOptions = { delimiter: ',', encoding: 'utf-8-sig', header_row: 1, sheet: null }
const summary: DatasetSummary = {
  filename: 'records.csv', format: 'csv', size_bytes: 2048, row_count: 20, column_count: 2,
  options, warnings: ['Leading-zero identifiers were preserved.', 'Multiple delimiters fit the sample. Verify the selected delimiter.'],
  columns: [
    { name: 'id', logical_type: 'text', storage_dtype: 'object' },
    { name: 'amount', logical_type: 'integer', storage_dtype: 'object' },
  ],
}
const preview: Preview = {
  staged_import_id: 'a'.repeat(32), revision: 'b'.repeat(32), expires_at: '2026-12-06T10:00:00Z',
  filename: summary.filename, format: 'csv', options, sheets: [], rows: [['001', '1200'], ['002', null]],
  replacing: false, dataset: summary,
}

function setup(handler: (path: string, init?: RequestInit) => Response | Promise<Response>) {
  const mock = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/health')) return Response.json({ status: 'ok' })
    if (path.endsWith('/sessions')) return Response.json({ dataset: null })
    return handler(path, init)
  })
  vi.stubGlobal('fetch', mock)
  render(<MemoryRouter><App /></MemoryRouter>)
  return mock
}

function selectFile(name: string) {
  fireEvent.change(document.querySelector('input[type=file]')!, {
    target: { files: [new File(['source'], name)] },
  })
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('uses CSV settings, displays real preview data, and confirms the reviewed revision', async () => {
  const version = { id: 'version', number: 'V01', parent_version_id: null, created_at: preview.expires_at,
    row_count: summary.row_count, column_count: summary.column_count }
  const diskDataset = { ...summary, id: 'dataset', initial_version_id: version.id, expires_at: preview.expires_at,
    active_version: version, original_version: version }
  const mock = setup(path => Response.json(path.endsWith('/confirm') ? diskDataset
    : path.endsWith('/sessions/current') ? { dataset: diskDataset }
      : path.includes('/profile?') ? {
        dataset_id: diskDataset.id, version, rows: 20, columns: 2, missing_cells: 0,
        missing_percent: 0, duplicate_excess: 0, duplicate_group_rows: 0, duplicate_groups: 0,
        source_bytes: 2048, snapshot_bytes: 1024, total_cells: 40, non_missing_cells: 40,
        type_distribution: { text: 1, integer: 1 }, column_summaries: [],
      } : preview))
  selectFile('records.csv')
  fireEvent.change(screen.getByRole('combobox', { name: 'Delimiter' }), { target: { value: ';' } })
  fireEvent.change(screen.getByRole('combobox', { name: 'Encoding' }), { target: { value: 'cp1252' } })
  fireEvent.change(screen.getByRole('spinbutton', { name: 'Header row' }), { target: { value: 0 } })
  fireEvent.click(screen.getByRole('button', { name: 'Preview dataset' }))
  const table = await screen.findByRole('table', { name: 'Preview · 2 of 20 rows' })
  expect(within(table).getByText('001').classList.contains('preview-number')).toBe(false)
  expect(within(table).getByText('1200').classList.contains('preview-number')).toBe(true)
  expect(within(table).getAllByRole('rowheader').map(cell => cell.textContent)).toEqual(['1', '2'])
  expect(screen.getByRole('region', { name: 'Preview · 2 of 20 rows' }).tabIndex).toBe(0)
  expect(screen.getByText('2 KiB').getAttribute('title')).toBe('2,048 bytes')
  expect(screen.queryByRole('heading', { name: 'Sample datasets' })).toBeNull()
  expect(within(table).getByText('null')).toBeTruthy()
  expect(within(screen.getByRole('region', { name: 'Import notes' }))
    .getByText('Leading-zero identifiers were preserved.')).toBeTruthy()
  expect(within(screen.getByRole('region', { name: 'Import warnings' }))
    .getByText(/Multiple delimiters/)).toBeTruthy()
  expect(screen.getByText('integer')).toBeTruthy()
  const upload = mock.mock.calls.find(([path]) => path.endsWith('/import/preview'))?.[1]?.body as FormData
  expect(JSON.parse(String(upload.get('options')))).toMatchObject({
    delimiter: ';', encoding: 'cp1252', header_row: null,
  })

  fireEvent.click(screen.getByRole('button', { name: 'Confirm import' }))
  expect(await screen.findByRole('heading', { name: 'Overview' })).toBeTruthy()
  expect(await screen.findByRole('heading', { name: 'records.csv' })).toBeTruthy()
  expect(screen.getByText('Preserved')).toBeTruthy()
  expect(await screen.findByText('2 KiB')).toBeTruthy()
  const request = mock.mock.calls.find(([path]) => path.endsWith('/confirm'))?.[1]
  expect(JSON.parse(String(request?.body))).toEqual({
    staged_import_id: preview.staged_import_id, revision: preview.revision, replace: false,
  })
})

test('shows loading and a server validation error, then retries successfully', async () => {
  let resolve!: (value: Response) => void
  const queued = new Promise<Response>(done => { resolve = done })
  let requests = 0
  setup(() => ++requests === 1 ? queued : Response.json(preview))
  selectFile('records.csv')
  fireEvent.click(screen.getByRole('button', { name: 'Preview dataset' }))
  expect(screen.getByText('Sending source and preparing preview…')).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Confirm import' }).disabled).toBe(true)
  resolve(Response.json({ error: { message: 'Malformed CSV record.' } }, { status: 422 }))
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Malformed CSV record.')
  fireEvent.click(screen.getByRole('button', { name: 'Preview dataset' }))
  expect(await screen.findByRole('table')).toBeTruthy()
})

test('lists Excel sheets, reparses with the chosen sheet, and cancels on the server', async () => {
  const inventory = { ...preview, format: 'xlsx', filename: 'book.xlsx', rows: [],
    options: { ...options, delimiter: null, encoding: null }, dataset: null, sheets: ['Empty', 'Sales'] }
  const mock = setup((path, init) => init?.method === 'DELETE' ? new Response(null, { status: 204 })
    : path.endsWith('/import/preview') ? Response.json(inventory)
      : Response.json({ ...preview, ...inventory, options: { ...inventory.options, sheet: 'Sales' },
        dataset: summary, rows: preview.rows }))
  selectFile('book.xlsx')
  fireEvent.click(screen.getByRole('button', { name: 'Read worksheets' }))
  const sheets = await screen.findByRole('combobox', { name: 'Worksheet' })
  expect(within(sheets).getByRole('option', { name: 'Empty' })).toBeTruthy()
  fireEvent.change(sheets, { target: { value: 'Sales' } })
  fireEvent.click(screen.getByRole('button', { name: 'Update preview' }))
  expect(await screen.findByRole('table')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Cancel import' }))
  await screen.findByRole('button', { name: 'Browse files' })
  const deleteCall = mock.mock.calls.find(([, init]) => init?.method === 'DELETE')
  expect(deleteCall?.[0]).toContain(preview.staged_import_id)
  expect(await screen.findByText('Workspace connected')).toBeTruthy()
  await waitFor(() => expect(screen.queryByRole('heading', { name: 'Review import' })).toBeNull())
})

test('stages a downloadable synthetic sample and requires explicit replacement approval', async () => {
  const mock = setup(() => Response.json({ ...preview, replacing: true }))
  const link = screen.getByRole('link', { name: 'Download Housing prices' })
  expect(link.getAttribute('href')).toBe('/api/v1/datasets/samples/housing-prices/download')
  fireEvent.click(screen.getByRole('button', { name: 'Preview Housing prices' }))
  expect(screen.getByText('Housing prices · Synthetic sample')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Preview dataset' }))
  const approval = await screen.findByRole('checkbox', { name: 'Replace the active dataset' })
  const confirm = screen.getByRole<HTMLButtonElement>('button', { name: 'Confirm import' })
  expect(confirm.disabled).toBe(true)
  fireEvent.click(approval)
  expect(confirm.disabled).toBe(false)
  fireEvent.change(screen.getByRole('combobox', { name: 'Delimiter' }), { target: { value: ';' } })
  expect(confirm.disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: 'Update preview' }))
  await screen.findByRole('table')
  expect(confirm.disabled).toBe(true)
  expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'Replace the active dataset' }).checked).toBe(false)
  expect(mock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
  expect(mock).toHaveBeenCalledWith('/api/v1/datasets/samples/housing-prices', expect.objectContaining({ method: 'POST' }))
})


test('restores and focuses the sample card when review is canceled', async () => {
  setup(() => Response.json(preview))
  fireEvent.click(screen.getByRole('button', { name: 'Preview Housing prices' }))
  expect(screen.queryByRole('heading', { name: 'Sample datasets' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Cancel import' }))
  const trigger = await screen.findByRole('button', { name: 'Preview Housing prices' })
  await waitFor(() => expect(document.activeElement).toBe(trigger))
})
test.each([
  ['SESSION_EXPIRED', 401],
  ['IMPORT_NOT_FOUND', 404],
])('allows a fresh preview after confirmation fails with %s', async (code, status) => {
  const mock = setup(path => path.endsWith('/confirm')
    ? Response.json({ error: { code, message: 'Preview unavailable.' } }, { status })
    : Response.json(preview))
  selectFile('records.csv')
  fireEvent.click(screen.getByRole('button', { name: 'Preview dataset' }))
  await screen.findByRole('table')
  fireEvent.click(screen.getByRole('button', { name: 'Confirm import' }))
  expect((await screen.findByRole('alert')).textContent).toContain('Start a fresh preview')
  expect(screen.queryByRole('table')).toBeNull()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Confirm import' }).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: 'Preview dataset' }))
  await screen.findByRole('table')
  expect(mock.mock.calls.filter(([path]) => path.endsWith('/sessions'))).toHaveLength(2)
})
