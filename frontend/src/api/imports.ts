export type FileFormat = 'csv' | 'xlsx' | 'json'
export type Cell = string | number | boolean | null

export type ImportOptions = {
  delimiter: ',' | ';' | '\t' | '|' | null
  encoding: 'utf-8-sig' | 'utf-16' | 'cp1252' | null
  header_row: number | null
  sheet: string | null
}

export type Column = {
  name: string
  logical_type: 'integer' | 'decimal' | 'boolean' | 'text' | 'categorical' | 'date' | 'datetime' | 'mixed' | 'uncertain'
  storage_dtype: string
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
}

export type Dataset = DatasetSummary & {
  id: string
  initial_version_id: string
  expires_at: string
}

class ImportRequestError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

type ActiveDataset = { dataset: Dataset | null }
export type ImportSource =
  | { kind: 'file'; file: File; format: FileFormat }
  | { kind: 'sample'; id: string; name: string; format: 'csv' }

const mutations = { 'X-Refyn-Import': '1' }

async function request<T>(path: string, options?: RequestInit): Promise<T> {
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
        throw new ImportRequestError(error.message, response.status)
      }
    }
    throw new ImportRequestError('Refyn could not complete the import request. Try again.', response.status)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

function json(method: 'POST' | 'PATCH', body: object): RequestInit {
  return { method, headers: { ...mutations, 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export async function stageImport(source: ImportSource, options: ImportOptions) {
  await request<ActiveDataset>('sessions', { method: 'POST', headers: mutations })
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

export function confirmImport(preview: Preview, replace: boolean) {
  return request<Dataset>('datasets/import/confirm', json('POST', {
    staged_import_id: preview.staged_import_id, revision: preview.revision, replace,
  }))
}

export async function cancelImport(id: string) {
  try {
    await request<void>(`datasets/import/preview/${id}`, { method: 'DELETE', headers: mutations })
  } catch (error) {
    if (!(error instanceof ImportRequestError && error.status === 404)) throw error
  }
}

export function currentDataset(signal: AbortSignal) {
  return request<ActiveDataset>('sessions/current', { signal })
}
