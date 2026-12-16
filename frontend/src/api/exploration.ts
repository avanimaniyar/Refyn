import { ImportRequestError, request } from './imports'
import type { Column, Dataset, Version } from './imports'

export type ExplorerColumn = Column & { id: string }
export type ColumnSummary = ExplorerColumn & {
  readiness?: Record<string, string>
  physical_missing?: number; policy_missing?: number
  missing: number; non_missing: number; distinct: number; missing_percent: number | null
  completeness_percent: number | null; uniqueness_percent: number | null
  missing_like_text: number; non_finite: number
}
export type DisplayValue = {
  kind: 'null' | 'absent' | 'empty' | 'whitespace' | 'text' | 'integer' | 'decimal' | 'boolean'
    | 'date' | 'datetime' | 'time' | 'duration' | 'nonfinite'
  text: string | null
  truncated: boolean
}
export type Bin = { label: string; count: number; lower: number | null; upper: number | null }
export type NumericStats = {
  valid: number; invalid: number; mean: number | null; median: number | null
  modes: number[]; mode_count: number; mode_frequency: number
  minimum: number | null; maximum: number | null; range: number | null
  sample_variance: number | null; sample_standard_deviation: number | null
  q1: number | null; q3: number | null; iqr: number | null; histogram: Bin[]; note: string | null
}
export type ColumnProfile = {
  dataset_id: string; version_id: string; column: ColumnSummary
  top_values: { value: DisplayValue; count: number; percent: number }[]
  remaining_distinct: number; remaining_count: number
  numeric: NumericStats | null
  temporal: {
    valid: number; invalid: number; earliest: string | null; latest: string | null
    distribution: Bin[]; note: string | null
  } | null
  text: { count: number; minimum_length: number; maximum_length: number; mean_length: number } | null
}
export type DatasetProfile = {
  physical_missing_cells?: number; policy_missing_cells?: number
  dataset_id: string; version: Version; filename: string; source_bytes: number; snapshot_bytes: number
  rows: number; columns: number; total_cells: number; missing_cells: number; non_missing_cells: number
  missing_percent: number | null; duplicate_excess: number; duplicate_group_rows: number; duplicate_groups: number
  type_distribution: Record<string, number>; column_summaries: ColumnSummary[]
}
export type Operator = 'equals' | 'not_equals' | 'contains' | 'greater_than' | 'less_than' | 'is_missing' | 'is_not_missing'
export type ViewQuery = {
  page: number; page_size: 25 | 50 | 100; search: string; columns?: string[]; issue_id?: string; highlight?: boolean
  sort_column?: string; direction?: 'asc' | 'desc'
  filter_column?: string; operator?: Operator; value?: string
}
export type RowsPage = {
  dataset_id: string; version_id: string; total_rows: number; matching_rows: number
  page: number; page_size: number; schema_columns: ExplorerColumn[]; columns: ExplorerColumn[]
  rows: { id: string; flags?: Record<string, string[]>; cells: DisplayValue[] }[]
}

type ReadTarget = Pick<Dataset, 'id'> & { active_version: Pick<Version, 'id'> }

function verify(dataset: ReadTarget, datasetId: string, versionId?: string) {
  if (datasetId !== dataset.id || versionId !== dataset.active_version.id) {
    throw new ImportRequestError('The active version changed. Reload the workspace.', 409)
  }
}

export async function getProfile(dataset: ReadTarget, signal: AbortSignal) {
  const profile = await request<DatasetProfile>(`datasets/${dataset.id}/profile?version_id=${dataset.active_version.id}`, { signal })
  verify(dataset, profile.dataset_id, profile.version?.id)
  return profile
}

export async function getColumnProfile(dataset: ReadTarget, column: string, signal: AbortSignal) {
  const detail = await request<ColumnProfile>(
    `datasets/${dataset.id}/profile/columns/${encodeURIComponent(column)}?version_id=${dataset.active_version.id}`, { signal },
  )
  verify(dataset, detail.dataset_id, detail.version_id)
  return detail
}

export async function getRows(dataset: ReadTarget, query: ViewQuery, signal: AbortSignal) {
  const page = await request<RowsPage>(`datasets/${dataset.id}/rows/query`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({ ...query, version_id: dataset.active_version.id }),
  })
  verify(dataset, page.dataset_id, page.version_id)
  return page
}

export function getCell(dataset: ReadTarget, row: string, column: string, signal: AbortSignal) {
  return request<DisplayValue>(
    `datasets/${dataset.id}/rows/${row}/cells/${column}?version_id=${dataset.active_version.id}`, { signal },
  )
}
