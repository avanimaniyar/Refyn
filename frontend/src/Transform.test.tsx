import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import type { Dataset } from './api/imports'
import type { Operation, Preview } from './api/transformations'

const original = { id: 'base', number: 'V01', parent_version_id: null, row_count: 3, column_count: 1, created_at: '' }
const active = { ...original, id: 'next', number: 'V02', parent_version_id: original.id }
const column = { id: 'price', name: 'unit_price', logical_type: 'decimal' as const, storage_dtype: 'object' }
const dataset: Dataset = {
  id: 'retail', filename: 'retail.csv', row_count: 3, column_count: 1, size_bytes: 18, format: 'csv',
  initial_version_id: original.id, original_version: original, active_version: original,
  expires_at: '', columns: [column], warnings: [], options: { delimiter: null, encoding: null, header_row: 1, sheet: null },
}
const operation: Operation = {
  id: 'rename_column', name: 'Rename column', category: 'transform', description: 'Change the name of a column.',
  schema_version: 1, parameter_schema: {}, input_requirements: 'Any column.',
  preconditions: ['Choose a unique name.'], effects: ['columns'], warnings: [], destructive: false,
}
const shape = { rows: 3, columns: 1 }
function reviewed(name = 'price_per_unit', hasChanges = true): Preview {
  return {
    dataset_id: dataset.id, preview_id: 'candidate', base_version: original, operation,
    parameters: { column_id: column.id, new_name: name }, candidate: shape,
    changes: { before: shape, after: shape, added_rows: 0, removed_rows: 0, added_columns: 0,
      removed_columns: 0, renamed_columns: Number(hasChanges), modified_cells: 0, changed_types: 0, affected_rows: 0,
      affected_columns: Number(hasChanges), row_order_changed: false, column_order_changed: false },
    created_at: new Date().toISOString(), expires_at: new Date(Date.now() + 60_000).toISOString(),
    examples: hasChanges ? [{ kind: 'column_renamed', row_id: null, column_id: column.id,
      before: { kind: 'text', text: column.name, truncated: false }, after: { kind: 'text', text: name, truncated: false },
    }] : [], warnings: [], has_changes: hasChanges,
  }
}
const failure = (status: number, code: string, message: string) => Response.json({ error: { code, message } }, { status })

function setup(override?: (path: string, init?: RequestInit) => Response | Promise<Response> | undefined) {
  const fetcher = vi.fn((path: string, init?: RequestInit) => {
    const response = override?.(path, init)
    if (response) return Promise.resolve(response)
    if (path.endsWith('/sessions/current')) return Promise.resolve(Response.json({ status: 'active', dataset }))
    if (path.includes('/operations?')) {
      const updated = path.includes('version_id=next')
      return Promise.resolve(Response.json({ dataset_id: dataset.id, version_id: updated ? active.id : original.id,
        operations: [operation], columns: [updated ? { ...column, name: 'price_per_unit' } : column] }))
    }
    if (path.includes('/preview?')) return Promise.resolve(Response.json(null))
    if (path.endsWith('/preview')) return Promise.resolve(Response.json(reviewed()))
    if (path.endsWith('/discard')) return Promise.resolve(new Response(null, { status: 204 }))
    if (path.endsWith('/apply')) return Promise.resolve(Response.json({
      preview_id: 'candidate', dataset: { ...dataset, active_version: active },
    }))
    throw Error('Unexpected route ' + path)
  })
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/transform']}><App /></MemoryRouter>)
  return fetcher
}

async function configure(name = 'price_per_unit') {
  const target = await screen.findByRole('combobox', { name: 'Target column' })
  fireEvent.change(target, { target: { value: column.id } })
  fireEvent.change(screen.getByRole('textbox', { name: 'New column name' }), { target: { value: name } })
  fireEvent.click(screen.getByRole('button', { name: 'Generate preview' }))
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('offers the registered operation, validates the form and applies only the reviewed candidate', async () => {
  const calls = setup()
  expect(await screen.findByRole('combobox', { name: 'Operation' })).toHaveProperty('value', 'rename_column')
  fireEvent.click(screen.getByRole('button', { name: 'Generate preview' }))
  expect(screen.getByRole('alert').textContent).toContain('Select a column')
  await configure()
  const table = await screen.findByRole('table', { name: 'Before and after' })
  expect(within(table).getByText('unit_price')).toBeTruthy()
  expect(within(table).getByText('price_per_unit')).toBeTruthy()
  expect(screen.getByText('V01')).toBeTruthy()
  expect(calls.mock.calls.some(([path]) => path.endsWith('/apply'))).toBe(false)
  const apply = screen.getByRole<HTMLButtonElement>('button', { name: 'Apply operation' })
  fireEvent.change(screen.getByRole('textbox', { name: 'New column name' }), { target: { value: 'different' } })
  expect(apply.disabled).toBe(true)
  expect(screen.getByText(/configuration changed/)).toBeTruthy()
  await configure()
  await waitFor(() => expect(apply.disabled).toBe(false))
  fireEvent.click(apply)
  expect(await screen.findByText('Operation applied. V02 is active.')).toBeTruthy()
  expect(screen.getByText('V02')).toBeTruthy()
  expect(await screen.findByRole('option', { name: 'price_per_unit' })).toBeTruthy()
  const sent = calls.mock.calls.find(([path]) => path.endsWith('/apply'))
  expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ dataset_id: 'retail', version_id: 'base', preview_id: 'candidate' })
})

test('discards without publishing and disables apply for a no-op', async () => {
  const calls = setup(path => path.endsWith('/preview') ? Response.json(reviewed('unit_price', false)) : undefined)
  await configure('unit_price')
  expect(await screen.findByText(/No changes to apply/)).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Apply operation' }).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: 'Discard preview' }))
  expect(await screen.findByText(/Preview discarded/)).toBeTruthy()
  expect(screen.getByText('V01')).toBeTruthy()
  expect(calls.mock.calls.some(([path]) => path.endsWith('/discard'))).toBe(true)
})

test('recovers a pending preview and disables an expired candidate', async () => {
  setup(path => path.includes('/preview?')
    ? Response.json({ ...reviewed(), expires_at: new Date(Date.now() - 1000).toISOString() }) : undefined)
  expect(await screen.findByText(/preview expired/i)).toBeTruthy()
  expect(screen.getByRole('textbox', { name: 'New column name' })).toHaveProperty('value', 'price_per_unit')
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Apply operation' }).disabled).toBe(true)
})

test('shows backend rename errors and retains the candidate on an apply failure', async () => {
  let invalid = true
  setup(path => {
    if (path.endsWith('/preview') && invalid) {
      invalid = false
      return failure(422, 'DUPLICATE_COLUMN_NAME', 'Column names must be unique.')
    }
    if (path.endsWith('/apply')) return failure(500, 'STORAGE_UNAVAILABLE', 'Storage is unavailable.')
  })
  await configure()
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Column names must be unique.')
  await configure()
  fireEvent.click(await screen.findByRole('button', { name: 'Apply operation' }))
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Storage is unavailable.')
  expect(screen.getByRole('table', { name: 'Before and after' })).toBeTruthy()
  expect(screen.getByText('V01')).toBeTruthy()
})

test('reloads active metadata after stale application', async () => {
  let changed = false
  setup(path => {
    if (path.endsWith('/apply')) {
      changed = true
      return failure(409, 'STALE_VERSION', 'The active version changed.')
    }
    if (changed && path.endsWith('/sessions/current')) {
      return Response.json({ status: 'active', dataset: { ...dataset, active_version: active } })
    }
  })
  await configure()
  fireEvent.click(await screen.findByRole('button', { name: 'Apply operation' }))
  expect(await screen.findByText('V02')).toBeTruthy()
  expect(await screen.findByRole('option', { name: 'price_per_unit' })).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toContain('The active version changed.')
  expect(screen.queryByRole('table', { name: 'Before and after' })).toBeNull()
})

test('ignores a late preview when workspace polling finds an expired session', async () => {
  let expire = false
  let finish!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { finish = resolve })
  setup(path => {
    if (path.endsWith('/preview')) return pending
    if (expire && path.endsWith('/sessions/current')) return Response.json({ status: 'expired', dataset: null })
  })
  await configure()
  await screen.findByText('Generating preview…')
  expire = true
  fireEvent(window, new Event('focus'))
  expect(await screen.findByRole('heading', { name: 'Workspace expired' })).toBeTruthy()
  finish(Response.json(reviewed()))
  expect(screen.queryByRole('table', { name: 'Before and after' })).toBeNull()
})
