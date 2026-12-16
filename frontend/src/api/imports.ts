export type FileFormat = 'csv' | 'xlsx' | 'json'
export type Cell = string | number | boolean | null

export type ImportOptions = {
  delimiter: ',' | ';' | '\t' | '|' | null
  encoding: 'utf-8-sig' | 'utf-16' | 'cp1252' | null
  header_row: number | null
  sheet: string | null
}

export type TypeEvidence = {
  dominant_type: Column['logical_type']; role: string; valid: number; missing: number
  incompatible: number; ambiguous: number; parse_success_rate: number | null
  exceptions: string[]; suggested_formats: string[]; suggested_locales: string[]; currency_symbols: string[]
}
export type MissingPolicy = { empty: boolean; whitespace: boolean; tokens: string[] }

export type Column = {
  name: string
  logical_type: 'integer' | 'decimal' | 'boolean' | 'text' | 'categorical' | 'date' | 'datetime' | 'mixed' | 'uncertain'
  storage_dtype: string
  type_source?: "inferred" | "confirmed"
  type_evidence?: TypeEvidence | null
  missing_policy?: MissingPolicy | null
}

export type DatasetSummary = {
  filename: string
  format: FileFormat
  size_bytes: number
  row_count: number
  column_count: number
  columns: Column[]
  options: ImportOptions
  warnings: string[]
}

export type Preview = {
  staged_import_id: string
  revision: string
  expires_at: string
  filename: string
  format: FileFormat
  sheets: string[]
  options: ImportOptions
  dataset: DatasetSummary | null
  rows: Cell[][]
  replacing: boolean
  replacing_name?: string
}

export type Version = {
  id: string
  number: string
  parent_version_id: string | null
  created_at: string
  row_count: number
  column_count: number
}

export type Dataset = DatasetSummary & {
  display_name?: string
  lineage?: { kind: string; left: string; right: string; left_version: string; right_version: string }
  id: string
  initial_version_id: string
  expires_at: string
  original_version: Version
  active_version: Version
  history_revision?: number
  can_undo?: boolean
  can_redo?: boolean
}

export class ImportRequestError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string, readonly details?: unknown) { super(message) }
}

export type WorkspaceSession = {
  dataset: Dataset | null
  status: 'none' | 'active' | 'expired'
  session: {
    created_at: string
    last_activity_at: string
    idle_expires_at: string
    absolute_expires_at: string
  } | null
}
export type ImportSource =
  | { kind: 'file'; file: File; format: FileFormat }
  | { kind: 'sample'; id: string; name: string; format: 'csv' | 'json' }

const mutations = { 'X-Refyn-Import': '1' }

export async function requestResponse(path: string, options?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`/api/v1/${path}`, { cache: 'no-store', credentials: 'same-origin', ...options })
  } catch {
    throw new Error('Could not connect to Refyn. Check the connection and try again.')
  }
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null)
    if (payload && typeof payload === 'object' && 'error' in payload) {
      const error = payload.error
      if (error && typeof error === 'object' && 'message' in error && typeof error.message === 'string') {
        const details = 'details' in error ? error.details : null
        if (details && typeof details === 'object' && 'record' in details && typeof details.record === 'number') {
          throw new Error(`${error.message} Check record ${details.record}.`)
        }
        throw new ImportRequestError(error.message, response.status, 'code' in error && typeof error.code === 'string' ? error.code : undefined, details)
      }
    }
    throw new ImportRequestError('Refyn could not complete the import request. Try again.', response.status)
  }
  return response
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await requestResponse(path, options)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function json(method: 'POST' | 'PATCH', body: object): RequestInit {
  return { method, headers: { ...mutations, 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export async function stageImport(source: ImportSource, options: ImportOptions) {
  await request<WorkspaceSession>('sessions', { method: 'POST', headers: mutations })
  if (source.kind === 'sample') {
    return request<Preview>(`datasets/samples/${source.id}`, { method: 'POST', headers: mutations })
  }
  const form = new FormData()
  form.append('file', source.file)
  form.append('options', JSON.stringify(options))
  return request<Preview>('datasets/import/preview', { method: 'POST', headers: mutations, body: form })
}

export function configureImport(id: string, options: ImportOptions) {
  return request<Preview>(`datasets/import/preview/${id}`, json('PATCH', options))
}

export function confirmImport(preview: Preview, replace: boolean, add = false) {
  return request<Dataset>('datasets/import/confirm', json('POST', {
    staged_import_id: preview.staged_import_id, revision: preview.revision, replace, ...(add ? { add } : {}),
  }))
}

export async function cancelImport(id: string) {
  try {
    await request<void>(`datasets/import/preview/${id}`, { method: 'DELETE', headers: mutations })
  } catch (error) {
    if (!(error instanceof ImportRequestError && (error.status === 404 || error.status === 401))) throw error
  }
}

export function currentDataset(signal: AbortSignal) {
  return request<WorkspaceSession>('sessions/current', { signal })
}

export function endWorkspace() {
  return request<void>('sessions/current', { method: 'DELETE', headers: mutations })
}
