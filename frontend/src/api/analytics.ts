import { ImportRequestError, request } from './imports'
import type { ColumnProfile, DisplayValue, ExplorerColumn } from './exploration'

export type AnalyticsTarget = { id: string; version: string }
type Versioned = { dataset_id: string; version_id: string }
export type Coverage = { total: number; valid: number; missing: number; incompatible: number }
export type Summary = Versioned & {
  total_rows: number; columns: ColumnProfile[]
  limits: { bins: number; categories: number; scatter_points: number; matrix_columns: number; periods: number }
}
export type Distribution = Versioned & {
  column: ExplorerColumn; coverage: Coverage
  bins: { label: string; count: number; lower: number; upper: number }[]
  box: {
    q1: number | null; median: number | null; q3: number | null; iqr: number | null
    lower_fence: number | null; upper_fence: number | null
    lower_whisker: number | null; upper_whisker: number | null
    flagged: number | null; reason: string | null
    examples: { position: number; value: number; stored: DisplayValue }[]
  }
}
export type Category = { kind: 'value' | 'other' | 'missing'; value: DisplayValue | null; count: number; percent: number | null }
export type Frequencies = Versioned & {
  column: ExplorerColumn; total: number; distinct: number; missing: number
  denominator: number; omitted_distinct: number; categories: Category[]
}
export type Scatter = Versioned & {
  x: ExplorerColumn; y: ExplorerColumn; group_column: ExplorerColumn | null; coverage: Coverage
  points: { x: number; y: number; position: number; group: number | null }[]
  groups: Category[]; sampled: boolean
}
export type Matrix = Versioned & {
  columns: ExplorerColumn[]
  cells: { coefficient: number | null; interval?: number[] | null; excluded?: number; pairs: number; reason: string | null }[][]
}
export type Series = Versioned & {
  date_column: ExplorerColumn; measure: ExplorerColumn | null; date_coverage: Coverage
  measure_coverage: Coverage | null; timezone: string; interval: string; aggregation: string
  periods: { start: string; rows: number; valid: number; value: number | null; gap_before: boolean }[]
  unavailable_periods: number
}
export type Insights = Versioned & {
  items: { rule: string; observation: string; columns: ExplorerColumn[]; evidence: Record<string, number | string>; limitation: string }[]
  correlation_columns: number; numerical_columns: number; omitted_insights: number
}

export async function readAnalytics<T extends Versioned>(
  target: AnalyticsTarget, path: string, options: URLSearchParams, signal: AbortSignal,
) {
  const query = new URLSearchParams(options)
  query.set('version_id', target.version)
  const url = `datasets/${encodeURIComponent(target.id)}/analytics/${path}?${query}`
  for (const delay of [0, 100, 300, 700]) {
    if (delay) await new Promise(resolve => window.setTimeout(resolve, delay))
    signal.throwIfAborted()
    try {
      const result = await request<T>(url, { signal })
      if (result.dataset_id !== target.id || result.version_id !== target.version) {
        throw new ImportRequestError('The active version changed. Reload the workspace.', 409, 'STALE_VERSION')
      }
      return result
    } catch (error) {
      if (!(error instanceof ImportRequestError) || error.code !== 'READ_BUSY' || delay === 700) throw error
    }
  }
  throw new Error('Analytics is temporarily busy.')
}
