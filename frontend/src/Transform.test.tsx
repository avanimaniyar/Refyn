import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import { useState } from 'react'
import { CleanConfiguration, cleanConfigurationError } from './CleanConfiguration'
import { TransformationReview } from './TransformationReview'
import type { Parameters } from './api/transformations'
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

function setup(override?: (path: string, init?: RequestInit) => Response | Promise<Response> | undefined, route = '/workspace/transform') {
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
  render(<MemoryRouter initialEntries={[route]}><App /></MemoryRouter>)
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
  const generate = screen.getByRole<HTMLButtonElement>('button', { name: 'Generate preview' })
  expect(generate.disabled).toBe(true)
  expect(screen.getByText(/Select a column and enter a name/)).toBeTruthy()
  expect(calls.mock.calls.some(([path]) => path.endsWith('/preview'))).toBe(false)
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

const fill = { ...operation, id: 'fill_missing', name: 'Fill missing values', category: 'Missing values' }
const duplicates = { ...operation, id: 'remove_duplicates', name: 'Remove duplicate rows', category: 'Duplicates' }

test('configures a recommended family without selecting a treatment or generating a preview', async () => {
  const calls = setup(path => path.includes('/operations?') ? Response.json({
    dataset_id: dataset.id, version_id: original.id, operations: [operation, fill, duplicates], columns: [column],
  }) : undefined, '/workspace/clean?operation=fill_missing&version=base&column=price')
  expect(await screen.findByRole('combobox', { name: 'Operation' })).toHaveProperty('value', 'fill_missing')
  expect(screen.getByRole('combobox', { name: 'Target column' })).toHaveProperty('value', 'price')
  expect(screen.getByRole('combobox', { name: 'Method' })).toHaveProperty('value', '')
  expect(screen.getByRole('option', { name: 'Median' })).toBeTruthy()
  expect(calls.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
  const tabs = screen.getByRole('tablist', { name: 'Cleaning categories' })
  expect(within(tabs).getByRole('tab', { name: 'Missing values' }).getAttribute('aria-selected')).toBe('true')
  fireEvent.mouseDown(within(tabs).getByRole('tab', { name: 'Duplicates' }), { button: 0, ctrlKey: false })
  expect(within(tabs).getByRole('tab', { name: 'Duplicates' }).getAttribute('aria-selected')).toBe('true')
  fireEvent.change(screen.getByRole('combobox', { name: 'Operation' }), { target: { value: 'remove_duplicates' } })
  expect(screen.getByRole('option', { name: 'Keep first' })).toBeTruthy()
  expect(screen.getByRole('option', { name: 'Keep last' })).toBeTruthy()
  expect(screen.getByRole('combobox', { name: 'Retention' })).toHaveProperty('value', '')
})

test('reviews and applies a cleaning preview through the shared version workflow', async () => {
  const calls = setup((path, init) => {
    if (path.includes('/operations?')) return Response.json({
      dataset_id: dataset.id, version_id: path.includes('version_id=next') ? active.id : original.id,
      operations: [fill], columns: [column],
    })
    if (path.endsWith('/preview') && init?.method === 'POST') return Response.json({
      ...reviewed(), operation: fill, parameters: { column_id: column.id, method: 'median' },
      summary: { 'Values filled': 1, 'Missing remaining': 0 },
      examples: [{ kind: 'cell', position: 2, column_id: column.id, before: { kind: 'null', text: null, truncated: false },
        after: { kind: 'decimal', text: '10.5', truncated: false } }],
    })
  }, '/workspace/clean?operation=fill_missing&version=base&column=price')
  const method = await screen.findByRole('combobox', { name: 'Method' })
  fireEvent.change(method, { target: { value: 'median' } })
  fireEvent.click(screen.getByRole('button', { name: 'Generate preview' }))
  expect(await screen.findByText('Values filled')).toBeTruthy()
  expect(screen.getByRole('rowheader', { name: 'Stored value · unit_price · Row 2' })).toBeTruthy()
  expect(calls.mock.calls.some(([path]) => path.endsWith('/apply'))).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: 'Apply operation' }))
  expect(await screen.findByText('Operation applied. V02 is active.')).toBeTruthy()
  fireEvent.change(await screen.findByRole('combobox', { name: 'Operation' }), { target: { value: 'fill_missing' } })
  expect(screen.queryByText('Operation applied. V02 is active.')).toBeNull()
})

function ConfigFixture({ operation, initial }: { operation: string; initial: Parameters }) {
  const [params, setParams] = useState(initial)
  return <CleanConfiguration operation={operation} columns={[column]} params={params} change={setParams}
    dataset={{ dataset_id: dataset.id, version_id: original.id }} refresh={() => {}} disabled={false} />
}

test('inspects exact flagged rows before selection and exposes the explicit all-flagged scope', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ dataset_id: dataset.id, version_id: original.id,
    column_id: column.id, kind: 'iqr', total: 1, page: 1, note: null,
    values: [{ row_id: 'flag', position: 17, count: 1, value: { kind: 'integer', text: '800', truncated: false } }],
  }))))
  render(<ConfigFixture operation="treat_outliers" initial={{ column_id: column.id, method: 'iqr' }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Inspect flagged observations' }))
  expect(await screen.findByText('1 flagged rows')).toBeTruthy()
  fireEvent.change(screen.getByRole('combobox', { name: 'Treatment scope' }), { target: { value: 'selected' } })
  const row = screen.getByRole('checkbox', { name: 'Row 17 · 800' })
  expect(row).toHaveProperty('checked', false)
  fireEvent.click(row)
  expect(screen.getByText('1 selected')).toBeTruthy()
  fireEvent.change(screen.getByRole('combobox', { name: 'Treatment scope' }), { target: { value: 'all' } })
  expect(screen.getByText(/Every row flagged by this method/)).toBeTruthy()
})

test('offers a category source and preserves the default non-destructive conversion policy', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ dataset_id: dataset.id, version_id: original.id,
    column_id: column.id, kind: 'categories', total: 1, page: 1, note: null,
    values: [{ row_id: 'category', position: 3, count: 1, value: { kind: 'text', text: 'north', truncated: false } }],
  }))))
  const view = render(<ConfigFixture operation="map_categories" initial={{ column_id: column.id }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Browse stored categories' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Map this label' }))
  const label = screen.getByRole('textbox', { name: 'Canonical label for north' })
  fireEvent.change(label, { target: { value: 'North' } })
  expect(label).toHaveProperty('value', 'North')
  view.unmount()
  render(<ConfigFixture operation="convert_type" initial={{ column_id: column.id }} />)
  fireEvent.change(screen.getByRole('combobox', { name: 'Target type' }), { target: { value: 'integer' } })
  expect(screen.getByRole('combobox', { name: 'Failure policy' })).toHaveProperty('value', 'reject')
  expect(screen.getByRole('option', { name: 'Preserve failed values' })).toBeTruthy()
  expect(screen.getByRole('option', { name: 'Replace failed values with null' })).toBeTruthy()
})

test('requires explicit locale and validates exact policy tokens', () => {
  const params = { column_id: column.id, target: 'decimal' }
  expect(cleanConfigurationError('convert_type', params, [column])).toMatch(/numeric locale/)
  expect(cleanConfigurationError('convert_type', { ...params, numeric_locale: 'plain' }, [column])).toBeUndefined()
  const policy = { empty: false, whitespace: false, tokens: ['NA'] }
  render(<ConfigFixture operation="set_missing_policy" initial={{ column_id: column.id, policy }} />)
  const empty = screen.getByLabelText('Count empty text as missing')
  fireEvent.click(empty)
  expect(empty).toHaveProperty('checked', true)
  expect(screen.getByLabelText(/Exact placeholder tokens/)).toHaveProperty('value', 'NA')
  expect(cleanConfigurationError('set_missing_policy', { column_id: column.id,
    policy: { ...policy, tokens: ['NA', 'NA'] } }, [column])).toMatch(/distinct/)
})

test('formats numerical preview metrics while keeping exact values available', () => {
  const preview: Preview = { ...reviewed(), operation: { ...operation, id: 'treat_outliers', category: 'Outliers' },
    parameters: { column_id: column.id, method: 'zscore', scope: 'selected' },
    summary: { Method: 'zscore', 'Lower bound': -7.499999999999999 },
  }
  render(<TransformationReview preview={preview} busy={false} matches expired={false} columns={[column]} apply={() => {}} discard={() => {}} />)
  expect(screen.getByText('-7.5')).toBeTruthy()
  expect(screen.getByText('Z-score', { exact: true })).toBeTruthy()
  const details = screen.getByText('Exact value').closest('details')
  expect(details?.open).toBe(false)
  fireEvent.click(screen.getByText('Exact value'))
  expect(details?.open).toBe(true)
  expect(screen.getByText('-7.499999999999999')).toBeTruthy()
})

test('labels blocked conversion evidence as unchanged and shows a resolution', () => {
  const preview: Preview = { ...reviewed(), operation: { ...operation, id: 'convert_type', category: 'Data types' },
    parameters: { column_id: column.id, failures: 'reject' }, has_changes: false,
    summary: { 'Failed conversions': 1 }, examples: [{
      kind: 'conversion_failure', row_id: 'stable-id', position: 7, column_id: column.id,
      before: { kind: 'text', text: '03/04/2024', truncated: false },
      after: { kind: 'text', text: '03/04/2024', truncated: false },
      reason: 'Use Parse or format dates to specify a different source format.',
    }],
  }
  render(<TransformationReview preview={preview} busy={false} matches expired={false} columns={[column]} apply={() => {}} discard={() => {}} />)
  expect(screen.getByRole('alert').textContent).toContain('The candidate is unchanged')
  expect(screen.getByText(/specify a different source format/)).toBeTruthy()
  expect(screen.getByRole('cell', { name: 'Unchanged' }).classList.contains('transform-candidate-value')).toBe(false)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Apply operation' }).disabled).toBe(true)
})
