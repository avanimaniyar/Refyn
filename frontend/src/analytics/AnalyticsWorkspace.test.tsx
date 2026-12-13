import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Dataset } from '../api/imports'
import type { ColumnProfile, ExplorerColumn } from '../api/exploration'
import AnalyticsWorkspace from './AnalyticsWorkspace'

vi.mock('./Plot', async importOriginal => {
  const actual = await importOriginal<typeof import('./Plot')>()
  return { ...actual, Plot: ({ label, traces, annotations, cellHover }: { label: string; traces: unknown[]; annotations?: unknown[]; cellHover?: unknown }) =>
    <figure aria-label={label}><pre>{JSON.stringify({ traces, annotations, cellHover })}</pre></figure> }
})

const baseColumn = { storage_dtype: 'object' }
const quantity: ExplorerColumn = { ...baseColumn, id: 'q', name: 'quantity', logical_type: 'integer' }
const price: ExplorerColumn = { ...baseColumn, id: 'p', name: 'price', logical_type: 'decimal' }
const region: ExplorerColumn = { ...baseColumn, id: 'r', name: 'region', logical_type: 'categorical' }
const day: ExplorerColumn = { ...baseColumn, id: 'd', name: 'day', logical_type: 'date' }
const stats = {
  valid: 4, invalid: 0, mean: 2, median: 2, modes: [1, 3], mode_count: 2, mode_frequency: 2,
  minimum: 1, maximum: 3, range: 2, sample_variance: 4 / 3, sample_standard_deviation: Math.sqrt(4 / 3),
  q1: 1, q3: 3, iqr: 2, histogram: [], note: null,
}
const detail = (col: ExplorerColumn): ColumnProfile => ({
  column: { ...col, missing: 1, non_missing: 4, distinct: 2, missing_percent: 20,
    completeness_percent: 80, uniqueness_percent: 50, missing_like_text: 0, non_finite: 0 },
  dataset_id: 'dataset', version_id: 'first', top_values: [], remaining_count: 0, remaining_distinct: 0,
  numeric: col === quantity || col === price ? stats : null,
  temporal: col === day ? { valid: 4, invalid: 0, earliest: '2025-01-01', latest: '2025-01-03', distribution: [], note: null } : null,
  text: null,
})
const original = { id: 'first', number: 'V01', parent_version_id: null, created_at: '', row_count: 5, column_count: 4 }
const dataset = { id: 'dataset', filename: 'fixture.csv', original_version: original, active_version: original } as Dataset
const second = { ...dataset, active_version: { ...original, id: 'second', number: 'V02', column_count: 2 } }
const limits = { bins: 100, categories: 30, scatter_points: 5000, matrix_columns: 8, periods: 1000 }
const coverage = { total: 5, valid: 4, missing: 1, incompatible: 0 }
const versioned = (version: string, payload: object) => Response.json({ dataset_id: dataset.id, version_id: version, ...payload })
const summary = (version: string, columns = [quantity, price, region, day]) =>
  versioned(version, { total_rows: 5, columns: columns.map(detail), limits })
const groups = [{ kind: 'value', value: { kind: 'text', text: 'North', truncated: false }, count: 3, percent: 75 },
  { kind: 'other', value: null, count: 1, percent: 25 }]
const distribution = (column: ExplorerColumn, value = 4) => ({
  column, coverage, bins: [{ lower: 1, upper: 3, count: value }],
  box: { q1: 1, median: 2, q3: 3, iqr: 2, lower_whisker: 1, upper_whisker: 3, flagged: 0, examples: [], reason: null },
})
function setup(overrides?: (path: string, query: URLSearchParams, version: string) => Response | Promise<Response> | undefined) {
  const mocked = vi.fn((path: string) => {
    const url = new URL(path, 'http://localhost')
    const endpoint = url.pathname.split('/').at(-1)!
    const version = url.searchParams.get('version_id')!
    return Promise.resolve(overrides?.(endpoint, url.searchParams, version) ?? (
      endpoint === 'summary' ? summary(version)
        : endpoint === 'distribution' ? versioned(version, distribution(url.searchParams.get('column_id') === 'q' ? quantity : price))
        : endpoint === 'categories' ? versioned(version, { column: region, denominator: 4, distinct: 2, missing: 1, omitted_distinct: 1, categories: groups })
        : endpoint === 'scatter' ? versioned(version, { x: quantity, y: price, coverage, points: [{ x: 1, y: 3, position: 2, group: null }], groups: [], sampled: true })
        : endpoint === 'correlation' ? versioned(version, { columns: [quantity, price], cells: [
          [{ coefficient: 1, pairs: 4 }, { coefficient: null, pairs: 1, reason: 'Requires at least two complete pairs.' }],
          [{ coefficient: null, pairs: 1 }, { coefficient: 1, pairs: 4 }],
        ] })
        : endpoint === 'time-series' ? versioned(version, { date_column: day, timezone: 'Calendar dates', aggregation: url.searchParams.get('aggregation'),
          interval: 'monthly', date_coverage: coverage, unavailable_periods: 0,
          periods: [{ start: '2025-01-01', rows: 4, valid: 4, value: 4, gap_before: false }] })
        : versioned(version, { items: [], correlation_columns: 2, numerical_columns: 2, omitted_insights: 0 })
    ))
  })
  vi.stubGlobal('fetch', mocked)
  return mocked
}
const tab = (name: string) => fireEvent.mouseDown(screen.getByRole('tab', { name }), { button: 0 })
const select = (name: string, value: string) => fireEvent.change(screen.getByRole('combobox', { name }), { target: { value } })

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('shows computed statistics, configures a histogram and preserves a separate Other bucket', async () => {
  const fetcher = setup()
  render(<AnalyticsWorkspace dataset={dataset} refresh={vi.fn()} />)
  const statTable = await screen.findByRole('table', { name: 'Numerical summary' })
  const tiedModes = within(statTable).getAllByText(/^2 tied/)
  expect(tiedModes).toHaveLength(2)
  const disclosure = tiedModes[0].closest('details')
  expect(disclosure?.open).toBe(false)
  fireEvent.click(tiedModes[0])
  expect(disclosure?.open).toBe(true)
  expect(disclosure?.textContent).toContain('1, 3')
  tab('Distributions')
  await screen.findByRole('figure', { name: 'Histogram of quantity' })
  select('Numerical column', 'p')
  fireEvent.change(screen.getByRole('spinbutton', { name: 'Histogram bins' }), { target: { value: '5' } })
  expect((await screen.findByRole('figure', { name: 'Histogram of price' })).textContent).toContain('"y":[4]')
  expect(fetcher.mock.calls.some(([url]) => url.includes('column_id=p&bins=5'))).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: 'Include missing values' }))
  expect(await screen.findByText('Other contains 1 omitted category.')).toBeTruthy()
  expect(fetcher.mock.calls.some(([url]) => url.includes('include_missing=true'))).toBe(true)
})

test('renders pair counts, navigation, time aggregation and empty insights', async () => {
  const fetcher = setup()
  render(<AnalyticsWorkspace dataset={dataset} refresh={vi.fn()} />)
  await screen.findByRole('table', { name: 'Numerical summary' })
  tab('Relationships')
  expect(await screen.findByText(/Showing a deterministic sample of 1 of 4/)).toBeTruthy()
  const table = await screen.findByRole('table', { name: 'Pearson coefficients and pair counts' })
  expect(within(table).getAllByText('Unavailable')).toHaveLength(2)
  const heatmap = JSON.parse((await screen.findByRole('figure', { name: 'Pearson correlation heatmap' })).textContent ?? '')
  expect(heatmap.annotations.map((cell: { text: string }) => cell.text)).toEqual(['1.00', '—', '—', '1.00'])
  expect(heatmap.cellHover[0][1]).toMatchObject({ coefficient: 'Unavailable', pairs: '1' })
  expect(within(table).getByText('Requires at least two complete pairs.')).toBeTruthy()
  tab('Time series')
  await screen.findByRole('figure', { name: 'Time-series line chart' })
  select('Aggregation', 'sum')
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url.includes('aggregation=sum&measure=q'))).toBe(true))
  tab('Insights')
  expect(await screen.findByText('No insight rules matched the eligible observations in this version.')).toBeTruthy()
})

test('ignores an old chart response after active version changes and clears dropped column configuration', async () => {
  let resolveOld!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { resolveOld = resolve })
  const fetcher = setup((path, query, version) => {
    if (path === 'summary' && version === 'second') return summary(version, [quantity, region])
    if (path === 'distribution' && version === 'first' && query.get('column_id') === 'p') return pending
  })
  const refresh = vi.fn()
  const { rerender } = render(<AnalyticsWorkspace dataset={dataset} refresh={refresh} />)
  await screen.findByRole('table', { name: 'Numerical summary' })
  tab('Distributions')
  select('Numerical column', 'p')
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url.includes('column_id=p'))).toBe(true))
  rerender(<AnalyticsWorkspace dataset={second} refresh={refresh} />)
  const chart = await screen.findByRole('figure', { name: 'Histogram of quantity' })
  await act(async () => resolveOld(versioned('first', distribution(price, 99))))
  expect(chart.textContent).toContain('"y":[4]')
  expect(screen.queryByRole('figure', { name: 'Histogram of price' })).toBeNull()
  expect(within(screen.getByRole('combobox', { name: 'Numerical column' })).queryByRole('option', { name: 'price' })).toBeNull()
})

test('plots unequal histogram intervals using their numerical widths and centers', async () => {
  setup((path, _query, version) => path === 'distribution' ? versioned(version, {
    ...distribution(quantity), bins: [{ lower: 0, upper: 1, count: 3 }, { lower: 1, upper: 5, count: 1 }],
  }) : undefined)
  render(<AnalyticsWorkspace dataset={dataset} refresh={vi.fn()} />)
  await screen.findByRole('table', { name: 'Numerical summary' })
  tab('Distributions')
  const figure = await screen.findByRole('figure', { name: 'Histogram of quantity' })
  expect(JSON.parse(figure.textContent ?? '').traces[0]).toMatchObject({
    x: [0.5, 3], width: [1, 4], y: [3, 1], customdata: ['[0, 1)', '[1, 5]'],
  })
})

test('shows the schema without repetitive statistics on zero-row versions', async () => {
  const fetcher = setup((path, _query, version) => path === 'summary' ? versioned(version, {
    total_rows: 0, columns: [detail(quantity)], limits,
  }) : undefined)
  render(<AnalyticsWorkspace dataset={dataset} refresh={vi.fn()} />)
  expect(await screen.findByText('This version has no rows. Statistics and charts are unavailable.')).toBeTruthy()
  expect(screen.getByText('Column schema (1)')).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()
  tab('Distributions')
  expect(screen.getByText('This version has no rows. Statistics and charts are unavailable.')).toBeTruthy()
  expect(fetcher).toHaveBeenCalledTimes(1)
})

test('compares methods and keeps sensitivity and policy links version-bound', async () => {
  const fetcher = setup((path, _query, version) => {
    if (path === 'sensitivity') return versioned(version, { scenarios: [
      {scenario:'Observed', pearson:.2, pairs:30}, {scenario:'Exclude IQR', pearson:.8, pairs:29, changed:1}],
      distributions:[{scenario:'Observed', valid:30}], bins:[], excluded:0 })
    if (path === 'missingness') return versioned(version, { rates:[{column:'quantity',physical:1,policy:2}],
      names:['quantity'], matrix:[], rows:[{rows:5}], patterns:[{rows:3}], groups:[], difference:null })
  })
  render(<AnalyticsWorkspace dataset={dataset} refresh={vi.fn()} />)
  await screen.findByRole('table', { name: 'Numerical summary' })
  tab('Sensitivity')
  expect(await screen.findByText('Outlier-sensitive relationship')).toBeTruthy()
  expect(screen.getByText('Review Y outliers').getAttribute('href')).toContain('column=p')
  tab('Missingness')
  expect((await screen.findByText('Edit analytical policy')).getAttribute('href')).toContain('version=first')
  await screen.findByRole('table', {name:'Co-missingness in shared rows'})
  tab('Relationships')
  select('Matrix method','Kendall')
  await waitFor(() => expect(fetcher.mock.calls.some(([url]) => url.includes('method=kendall'))).toBe(true))
})
