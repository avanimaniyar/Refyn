import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from '../App'
import type { ColumnProfile, DatasetProfile, ExplorerColumn, RowsPage, ViewQuery } from '../api/exploration'
import type { Dataset } from '../api/imports'

const columns: ExplorerColumn[] = [
  { id: 'a'.repeat(32), name: 'amount', logical_type: 'integer', storage_dtype: 'object' },
  { id: 'b'.repeat(32), name: 'label', logical_type: 'text', storage_dtype: 'object' },
]
const version = { id: 'v', number: 'V01', parent_version_id: null, created_at: '', row_count: 47, column_count: 2 }
const dataset: Dataset = {
  id: 'dataset', filename: 'example.csv', size_bytes: 2048, row_count: 47, column_count: 2, format: 'csv',
  initial_version_id: version.id, active_version: version, original_version: version, expires_at: '',
  columns, options: { delimiter: ',', encoding: 'utf-8-sig', header_row: 1, sheet: null }, warnings: [],
}
const summary = {
  ...columns[0], non_missing: 43, missing: 4, distinct: 20, missing_percent: 8.51,
  uniqueness_percent: 46.51, completeness_percent: 91.49, missing_like_text: 0, non_finite: 0,
}
const overview: DatasetProfile = {
  dataset_id: dataset.id, version, filename: dataset.filename, source_bytes: dataset.size_bytes, snapshot_bytes: 1000,
  rows: 47, columns: 2, total_cells: 94, missing_cells: 4, non_missing_cells: 90, missing_percent: 4.255,
  duplicate_excess: 2, duplicate_group_rows: 3, duplicate_groups: 1,
  type_distribution: { integer: 1, text: 1 }, column_summaries: [summary],
}
const inspector: ColumnProfile = {
  dataset_id: dataset.id, version_id: version.id, column: summary,
  numeric: { valid: 43, invalid: 0, mean: 12, median: 13, modes: [10], mode_count: 1, mode_frequency: 3,
    minimum: 2, maximum: 20, range: 18, sample_variance: 5, sample_standard_deviation: 2.24,
    q1: 6, q3: 16, iqr: 10, histogram: [{ label: '2 to 20', count: 43, lower: 2, upper: 20 }], note: null },
  temporal: null, text: null, top_values: [], remaining_distinct: 0, remaining_count: 0,
}

function page(query: ViewQuery, replacement?: string): RowsPage {
  const visible = columns.filter(column => !query.columns || query.columns.includes(column.id))
  const row = [
    { kind: 'integer' as const, text: query.sort_column ? '2' : '10', truncated: false },
    { kind: 'text' as const, text: replacement ?? (query.page === 2 ? 'page two' : 'NA'), truncated: false },
  ]
  return {
    dataset_id: dataset.id, version_id: version.id, total_rows: 47,
    matching_rows: (query.search || query.filter_column) ? 1 : 47,
    page: query.page, page_size: query.page_size, columns: visible, schema_columns: columns,
    rows: [{ id: 'row-id', cells: visible.map(column => row[columns.indexOf(column)]) }],
  }
}

function setup(path: string, respond?: (path: string, init?: RequestInit) => Response | Promise<Response> | undefined) {
  const fetcher = vi.fn((url: string, init?: RequestInit) => {
    const response = respond?.(url, init)
    if (response) return Promise.resolve(response)
    if (url.endsWith('/sessions/current')) return Promise.resolve(Response.json({ status: 'active', dataset }))
    if (url.includes('/profile/columns/')) return Promise.resolve(Response.json(inspector))
    if (url.includes('/profile?')) return Promise.resolve(Response.json(overview))
    return Promise.resolve(Response.json(page(JSON.parse(String(init?.body)))))
  })
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={[`/workspace/${path}`]}><App /></MemoryRouter>)
  return fetcher
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('renders backend Overview metrics and links stable columns to the inspector', async () => {
  setup('overview')
  expect(await screen.findByText('4.26%')).toBeTruthy()
  expect(screen.getByText('2 KiB')).toBeTruthy()
  expect(screen.getByText(/3 rows in 1 duplicate group/)).toBeTruthy()
  fireEvent.click(screen.getByRole('link', { name: 'amount' }))
  const panel = await screen.findByRole('complementary', { name: 'Column inspector' })
  expect(await within(panel).findByText('Sample variance (ddof=1)')).toBeTruthy()
  expect(within(panel).getByText('Histogram')).toBeTruthy()
  fireEvent.click(within(panel).getByRole('button', { name: 'Collapse column inspector' }))
  expect(screen.queryByRole('complementary', { name: 'Column inspector' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Show inspector' }))
  expect(await screen.findByText('Histogram')).toBeTruthy()
})

test('announces profile loading and can retry an error', async () => {
  let resolve!: (response: Response) => void
  const pending = new Promise<Response>(done => { resolve = done })
  let first = true
  setup('overview', path => {
    if (path.includes('/profile?') && first) { first = false; return pending }
    return undefined
  })
  expect(await screen.findByText('Calculating dataset profile…')).toBeTruthy()
  resolve(Response.json({ error: { message: 'Profile unavailable' } }, { status: 500 }))
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Profile unavailable')
  fireEvent.click(screen.getByRole('button', { name: 'Retry profile' }))
  expect(await screen.findByRole('table', { name: 'Column summary' })).toBeTruthy()
})

test('paginates, sorts, and requests only visible columns', async () => {
  const fetcher = setup('data-explorer')
  const table = await screen.findByRole('table', { name: 'Dataset table' })
  expect(within(table).getByText('NA')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
  expect(await screen.findByText('page two')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Sort by amount' }))
  await waitFor(() => expect(screen.getAllByRole('columnheader').find(item => item.getAttribute('aria-sort') === 'ascending')).toBeTruthy())
  fireEvent.click(screen.getByText('Visible columns', { exact: false }))
  fireEvent.click(screen.getByRole('checkbox', { name: 'label' }))
  await waitFor(() => expect(screen.getAllByRole('columnheader')).toHaveLength(2))
  const body = JSON.parse(String(fetcher.mock.calls.at(-1)?.[1]?.body))
  expect(body).toMatchObject({ columns: [columns[0].id], page: 1, sort_column: columns[0].id })
})

test('applies a typed filter and clears the view without mutating data', async () => {
  const fetcher = setup('data-explorer')
  await screen.findByRole('table', { name: 'Dataset table' })
  expect(screen.queryByRole('form', { name: 'Column filters' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Filters' }))
  fireEvent.change(screen.getByRole('combobox', { name: 'Filter column' }), { target: { value: columns[0].id } })
  fireEvent.change(screen.getByRole('combobox', { name: 'Operator' }), { target: { value: 'greater_than' } })
  fireEvent.change(screen.getByRole('textbox', { name: 'Filter value' }), { target: { value: '7' } })
  fireEvent.click(screen.getByRole('button', { name: 'Apply filter' }))
  expect(await screen.findByText('1 matching rows of 47')).toBeTruthy()
  let body = JSON.parse(String(fetcher.mock.calls.at(-1)?.[1]?.body))
  expect(body).toMatchObject({ operator: 'greater_than', value: '7', filter_column: columns[0].id })
  expect(screen.queryByRole('form', { name: 'Column filters' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Filters' }))
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Filter value' }).value).toBe('7')
  fireEvent.change(screen.getByRole('textbox', { name: 'Filter value' }), { target: { value: '8' } })
  fireEvent.click(screen.getByRole('button', { name: 'Cancel filter edit' }))
  expect(screen.getByText(/Greater than.*7/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Remove column filter' }))
  await screen.findByRole('table', { name: 'Dataset table' })
  body = JSON.parse(String(fetcher.mock.calls.at(-1)?.[1]?.body))
  expect(body).not.toHaveProperty('filter_column')
  expect(fetcher.mock.calls.every(([path]) => !path.includes('/transformations'))).toBe(true)
})

test('debounces search and ignores out-of-order responses', async () => {
  let resolve!: (response: Response) => void
  const late = new Promise<Response>(done => { resolve = done })
  const fetcher = setup('data-explorer', (_path, init) => {
    if (!init?.body) return undefined
    const query = JSON.parse(String(init?.body))
    if (query.search === 'old') return late
    if (query.search === 'new') return Response.json(page(query, 'new result'))
    return undefined
  })
  await screen.findByRole('table', { name: 'Dataset table' })
  const input = screen.getByRole('searchbox', { name: 'Search rows' })
  fireEvent.change(input, { target: { value: 'old' } })
  expect(screen.getByText('Searching rows…')).toBeTruthy()
  await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => String(init?.body).includes('"old"'))).toBe(true))
  fireEvent.change(input, { target: { value: 'new' } })
  expect(await screen.findByText('new result')).toBeTruthy()
  resolve(Response.json(page({ page: 1, page_size: 25, search: 'old' }, 'old result')))
  await waitFor(() => expect(screen.getByText('new result')).toBeTruthy())
  expect(screen.queryByText('old result')).toBeNull()
})

test('opens a single stored cell when the table value is truncated', async () => {
  setup('data-explorer', (path, init) => {
    if (path.includes('/cells/')) return Response.json({ kind: 'text', text: 'The complete stored value', truncated: false })
    if (path.endsWith('/rows/query')) {
      const result = page(JSON.parse(String(init?.body)))
      result.rows[0].cells[1] = { kind: 'text', text: 'The complete', truncated: true }
      return Response.json(result)
    }
    return undefined
  })
  const trigger = await screen.findByRole('button', { name: 'View full label value, row 1' })
  fireEvent.click(trigger)
  const dialog = screen.getByRole('dialog', { name: 'Full value · label' })
  expect(await within(dialog).findByText('The complete stored value')).toBeTruthy()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
  await waitFor(() => expect(document.activeElement).toBe(trigger))
})

const finding = {
  id: 'c'.repeat(32), title: 'Missing values', severity: 'high', affected: 4, applicable: 10,
  percent: 40, column_ids: [columns[0].id], rule: 'missing', explanation: 'The field is null or absent.',
  scores: true, counts: {},
}
const suggestion = {
  id: 'review', issue_id: finding.id, action: 'Review missing values', column_ids: finding.column_ids, family: 'missing_values',
  estimated_affected: 4, rationale: finding.explanation, preconditions: 'Confirm the source.',
  risks: 'Filling can hide missingness.', alternatives: 'Keep the stored values.',
}
const scoped = { dataset_id: dataset.id, version_id: version.id }
const qualityAssessment = {
  ...scoped, score: 80.25, methodology_version: 'refyn-quality-v1', explanation: 'Structural checks.',
  dimensions: [
    { key: 'completeness', score: 60, applicable: true, weight: 30, effective_weight: 100, numerator: 6,
      denominator: 10, explanation: 'Confirmed missing values', excluded_checks: ['Text placeholders'] },
    { key: 'validity', score: null, applicable: false, unavailable_reason: 'No native numbers.', weight: 20, effective_weight: 0, numerator: 0,
      denominator: 0, explanation: 'Finite native numbers', excluded_checks: [] },
  ],
  issues: [finding], columns, missing_cells: 4, missing_percent: 40, missing_like: 0, empty_strings: 0,
  whitespace_only: 0, placeholder_tokens: 0, duplicate_excess: 0, duplicate_groups: 0, duplicate_group_rows: 0,
}

function qualityResponse(path: string) {
  if (path.includes('/quality?')) return Response.json(qualityAssessment)
  if (path.includes('/recommendations?')) return Response.json({ ...scoped, recommendations: [suggestion] })
  if (path.includes('/quality/issues/')) return Response.json({
    ...scoped, issue: finding, examples: [{ row_id: 'row-1', position: 3, values: [
      { column_id: columns[0].id, value: { kind: 'null', text: null, truncated: false } },
    ] }], recommendations: [suggestion],
  })
  if (path.includes('/quality/outliers?')) {
    const zscore = path.includes('method=zscore')
    return Response.json({ ...scoped, method: zscore ? 'zscore' : 'iqr', columns: [
      { column_id: columns[0].id, observations: 20, excluded: 1, flagged: zscore ? 1 : 2,
        percent: zscore ? 5 : 10, lower: 0, upper: 10, reason: null },
    ] })
  }
}

test('shows quality applicability, methodology, priority filtering, recommendations, and exact issue navigation', async () => {
  const calls = setup('data-quality', qualityResponse)
  expect((await screen.findByRole('meter', { name: 'Structural quality score' })).getAttribute('aria-valuenow')).toBe('80.25')
  expect(screen.getByText('No applicable checks. No native numbers.')).toBeTruthy()
  expect(screen.getByText('1 of 2 dimensions evaluated')).toBeTruthy()
  expect(screen.getByRole('meter', { name: 'completeness score' })).toBeTruthy()
  expect(screen.queryByRole('meter', { name: 'validity score' })).toBeNull()
  expect(screen.getByText('100% effective weight · 30% original')).toBeTruthy()
  fireEvent.click(screen.getByText('Scoring methodology'))
  expect(screen.getByText(/weighted mean redistributes/)).toBeTruthy()
  const priority = screen.getByRole('combobox', { name: 'Priority' })
  fireEvent.change(priority, { target: { value: 'informational' } })
  expect(screen.getByText('No issues match this priority.')).toBeTruthy()
  fireEvent.change(priority, { target: { value: 'high' } })
  expect(await screen.findByText('Review missing values · amount')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Missing values' }))
  const panel = await screen.findByRole('dialog')
  expect(await within(panel).findByRole('rowheader', { name: '3' })).toBeTruthy()
  const references = within(panel).getByText('Technical row references').closest('details')
  expect(references?.open).toBe(false)
  fireEvent.click(within(panel).getByText('Technical row references'))
  expect(references?.open).toBe(true)
  expect(within(panel).getByText('row-1')).toBeTruthy()
  expect(within(panel).getByText('Filling can hide missingness.')).toBeTruthy()
  expect(within(panel).getByRole('link', { name: 'Configure treatment' }).getAttribute('href')).toBe(
    `/workspace/clean?operation=fill_missing&version=${version.id}&column=${columns[0].id}`,
  )
  fireEvent.click(within(panel).getByRole('link', { name: 'View in Data Explorer' }))
  await screen.findByText('Issue-filtered view')
  await screen.findByRole('table', { name: 'Dataset table' })
  expect(JSON.parse(String(calls.mock.calls.at(-1)?.[1]?.body))).toMatchObject({ issue_id: finding.id })
  fireEvent.click(screen.getByRole('button', { name: 'Clear issue filter' }))
  expect(screen.queryByText('Issue-filtered view')).toBeNull()
})

test('switches outlier methods and ignores a late response for the previous method', async () => {
  let resolveIqr!: (response: Response) => void
  const old = new Promise<Response>(resolve => { resolveIqr = resolve })
  setup('data-quality', path => path.includes('method=iqr') ? old : qualityResponse(path))
  const method = await screen.findByRole('combobox', { name: 'Method' })
  fireEvent.change(method, { target: { value: 'zscore' } })
  expect(await screen.findByText('1 · 5%')).toBeTruthy()
  resolveIqr(Response.json({ ...scoped, method: 'iqr', columns: [] }))
  await waitFor(() => expect(screen.getByText('1 · 5%')).toBeTruthy())
  expect(screen.queryByText('No numerical columns in this version.')).toBeNull()
})

test('advertises assessment loading, handles errors, and shows the score in Overview', async () => {
  let resolve!: (response: Response) => void
  const pending = new Promise<Response>(done => { resolve = done })
  let first = true
  setup('overview', path => {
    if (path.includes('/quality?') && first) { first = false; return pending }
    return qualityResponse(path)
  })
  expect(await screen.findByText('Loading quality assessment…')).toBeTruthy()
  resolve(Response.json({ error: { message: 'Read busy' } }, { status: 429 }))
  fireEvent.click(await screen.findByRole('button', { name: 'Retry quality' }))
  expect(await screen.findByText('80.25 / 100')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'View Data Quality' })).toBeTruthy()
})

test('refreshes the workspace when a quality request finds an expired session', async () => {
  let expired = false
  setup('data-quality', path => {
    if (expired && path.endsWith('/sessions/current')) return Response.json({ status: 'expired', dataset: null })
    if (path.includes('/quality?')) {
      expired = true
      return Response.json({ error: { message: 'Session expired' } }, { status: 401 })
    }
    return undefined
  })
  await waitFor(() => expect(expired).toBe(true))
  expect(await screen.findByText('Workspace expired')).toBeTruthy()
})

test('shows exact outlier bounds and groups matching advice with separate evidence links', async () => {
  const action = 'Inspect flagged values in context'
  const issues = [
    { ...finding, id: 'iqr', title: 'Potential IQR outliers' },
    { ...finding, id: 'zscore', title: 'Potential Z-score outliers' },
    { ...finding, id: 'other', title: 'Separate finding' },
  ]
  const recommendations = issues.map((issue, index) => ({
    ...suggestion, id: issue.id + '-advice', issue_id: issue.id, family: 'outlier_review',
    action, estimated_affected: index + 1, preconditions: index === 2 ? 'Another precondition.' : suggestion.preconditions,
  }))
  setup('data-quality', path => {
    if (path.includes('/quality?')) return Response.json({ ...qualityAssessment, issues })
    if (path.includes('/recommendations?')) return Response.json({ ...scoped, recommendations })
    if (path.includes('/quality/outliers?')) return Response.json({ ...scoped, method: 'iqr', columns: [
      { column_id: columns[0].id, observations: 20, excluded: 0, flagged: 1, percent: 5,
        lower: -0.0000123456789, upper: 12345678.9012345, reason: null },
    ] })
    return qualityResponse(path)
  })
  expect(await screen.findByText('-1.235E-5 to 1.235E7')).toBeTruthy()
  fireEvent.click(screen.getByText('Exact bounds'))
  expect(screen.getByText('-0.0000123456789')).toBeTruthy()
  expect(screen.getByText('12345678.9012345')).toBeTruthy()
  const groups = await screen.findAllByText(action + ' · amount')
  expect(groups).toHaveLength(2)
  fireEvent.click(groups[0])
  expect(screen.getByRole('button', { name: 'Inspect Potential IQR outliers · 1 flagged' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Inspect Potential Z-score outliers · 2 flagged' })).toBeTruthy()
  expect(screen.getByText('Each method has its own evidence. Flagged rows may overlap.')).toBeTruthy()
})

test('clears an inspector link to a column missing from the active schema', async () => {
  const dropped = 'c'.repeat(32)
  const fetcher = setup(`data-explorer?column=${dropped}`)
  const table = await screen.findByRole('table', { name: 'Dataset table' })
  expect(screen.queryByRole('complementary', { name: 'Column inspector' })).toBeNull()
  expect(fetcher.mock.calls.every(([url]) => !url.includes(`/profile/columns/${dropped}`))).toBe(true)
  fireEvent.click(within(table).getByRole('button', { name: 'Inspect amount' }))
  expect(await screen.findByRole('complementary', { name: 'Column inspector' })).toBeTruthy()
})
