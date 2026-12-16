import type { DisplayValue, ExplorerColumn } from './exploration'
import { ImportRequestError, request } from './imports'
import type { Dataset, Version } from './imports'

export type Target = { dataset_id: string; version_id: string }
export type Parameters = Record<string, unknown>
export type Operation = {
  portability?: 'column_bound' | 'dataset_bound' | 'conditional'
  id: string; name: string; category: string; group?: 'Columns' | 'Rows' | 'Ordering' | 'Features' | null; description: string; schema_version: number
  parameter_schema: Record<string, unknown>; input_requirements: string; preconditions: string[]
  effects: ('rows' | 'columns' | 'values' | 'ordering' | 'types')[]; warnings: string[]; destructive: boolean
}
export type StructuralLimits = { filter_conditions: number; sort_keys: number }
export type Operations = Target & { operations: Operation[]; columns: ExplorerColumn[]; limits?: StructuralLimits }
export type Shape = { rows: number; columns: number }
export type ChangeSummary = {
  before: Shape; after: Shape; added_rows: number; removed_rows: number; added_columns: number
  removed_columns: number; renamed_columns: number; modified_cells: number; changed_types: number
  affected_rows: number; affected_columns: number; row_order_changed: boolean; column_order_changed: boolean
}
export type Preview = {
  impact?: { metric: string; before: number | null; after: number | null }[]
  dataset_id: string; preview_id: string; base_version: Version; operation: Operation; parameters: Parameters
  candidate: Shape; changes: ChangeSummary; warnings: string[]; created_at: string; expires_at: string; has_changes: boolean
  summary?: Record<string, unknown>
  redo_versions?: number
  examples: { kind: string; position?: number | null; row_id: string | null; column_id: string | null; before: DisplayValue | null; after: DisplayValue | null
    context?: { column_id: string; value: DisplayValue } | null; reason?: string | null }[]
}
export type InspectionKind = 'categories' | 'mode' | 'iqr' | 'zscore'
type Inspection = Target & {
  column_id: string; kind: InspectionKind; total: number; page: number; note: string | null
  values: { row_id: string; position: number; count: number; value: DisplayValue; selector?: string | null; source_text?: string | null }[]
}
type Applied = { dataset: Dataset; preview_id: string }

const query = (target: Target) => new URLSearchParams(target).toString()
const post = (body: object): RequestInit => ({
  method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Refyn-Import': '1' }, body: JSON.stringify(body),
})
function check(agrees: boolean) {
  if (!agrees) throw new ImportRequestError('The active version changed. Reload the workspace.', 409, 'STALE_VERSION')
}

export async function getOperations(target: Target, signal: AbortSignal) {
  const data = await request<Operations>(`transformations/operations?${query(target)}`, { signal })
  check(data.dataset_id === target.dataset_id && data.version_id === target.version_id)
  return data
}

export async function getPreview(target: Target, signal: AbortSignal) {
  const preview = await request<Preview | null>(`transformations/preview?${query(target)}`, { signal })
  if (preview) check(preview.dataset_id === target.dataset_id && preview.base_version.id === target.version_id)
  return preview
}

export async function createPreview(target: Target, operation: string, parameters: Parameters) {
  const preview = await request<Preview>('transformations/preview', post({ ...target, operation, parameters }))
  check(preview.dataset_id === target.dataset_id && preview.base_version.id === target.version_id)
  return preview
}

export async function applyPreview(target: Target, preview_id: string, approveRedoDiscard = false) {
  const result = await request<Applied>('transformations/apply', post({ ...target, preview_id,
    ...(approveRedoDiscard ? { approve_redo_discard: true } : {}) }))
  check(result.preview_id === preview_id && result.dataset.id === target.dataset_id
    && result.dataset.active_version.parent_version_id === target.version_id)
  return result
}

export async function inspectValues(target: Target, column: string, kind: InspectionKind, page: number, signal: AbortSignal) {
  const path = `transformations/values?${new URLSearchParams({ ...target, column_id: column, kind, page: String(page) })}`
  const read = () => request<Inspection>(path, { signal })
  const retry = async (): Promise<Inspection> => {
    for (const delay of [100, 300, 700]) {
      signal.throwIfAborted()
      try {
        return await read()
      } catch (error) {
        if (!(error instanceof ImportRequestError) || error.code !== 'READ_BUSY') throw error
        await new Promise(resolve => window.setTimeout(resolve, delay))
      }
    }
    signal.throwIfAborted()
    return read()
  }
  const data = await retry()
  check(data.dataset_id === target.dataset_id && data.version_id === target.version_id && data.column_id === column && data.kind === kind)
  return data
}

export function discardPreview(target: Target, preview_id: string) {
  return request<void>('transformations/discard', post({ ...target, preview_id }))
}
