
import type { RowsPage } from './exploration'
import { request } from './imports'
import type { Dataset, Version } from './imports'
import type { Assessment } from './quality'
import type { ChangeSummary, Preview } from './transformations'

export type Direction = 'undo' | 'redo'
export type HistoryData = { dataset: Dataset; versions: Version[] }
export type VersionRecord = {
  version: Version; operation: string; parameters: Record<string, unknown>
  transformation: {
    name: string; category: string; input_version_id: string; output_version_id: string
    targets: { column_id: string; before_name: string | null; after_name: string | null; logical_type: string | null }[]
    impact?: Preview['impact'] | null; changes: ChangeSummary; warnings: string[]; summary: Record<string, unknown>; applied_at: string
  } | null
}
export type VersionMetrics = {
  version: Version; missing_cells: number; physical_missing_cells?: number; policy_missing_cells?: number; missing_like: number; duplicate_excess: number
  score: number | null; dimensions: Assessment['dimensions']; confirmed_issues: number; methodology_version: string
}
export type Comparison = {
  before: VersionMetrics; after: VersionMetrics; changes: ChangeSummary
  score_difference: number | null; coverage_changed: boolean
  examples: (Preview['examples'][number] & {
    before_position: number | null; after_position: number | null; column_name: string | null
  })[]
}

const path = (id: string) => `datasets/${encodeURIComponent(id)}/history`
const versionPath = (id: string, version: string) => `${path(id)}/versions/${encodeURIComponent(version)}`

export const getHistory = (id: string, signal: AbortSignal) => request<HistoryData>(path(id), { signal })
export const getVersion = (id: string, version: string, signal: AbortSignal) =>
  request<VersionRecord>(versionPath(id, version), { signal })
export const getHistoricalRows = (id: string, version: string, page: number, signal: AbortSignal) =>
  request<RowsPage>(`${versionPath(id, version)}/rows?page=${page}`, { signal })
export const getComparison = (id: string, before: string, after: string, signal: AbortSignal) =>
  request<Comparison>(`${path(id)}/comparison?${new URLSearchParams({ before, after })}`, { signal })
export const navigateHistory = (dataset: Dataset, direction: Direction, discardPreview?: string) =>
  request<Dataset>(`${path(dataset.id)}/${direction}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Refyn-Import': '1' },
    body: JSON.stringify({ dataset_id: dataset.id, version_id: dataset.active_version.id,
      history_revision: dataset.history_revision ?? 0, discard_preview_id: discardPreview }),
  })
