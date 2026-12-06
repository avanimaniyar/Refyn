import { request, requestResponse } from './imports'
import type { Dataset, Version } from './imports'

export type ExportCapabilities = {
  dataset: Dataset; versions: Version[]; quality_score: number | null
  warnings: Record<string, string[]>; replay_unsupported: string[]; xlsx_available: boolean
  max_artifact_bytes: number; max_xlsx_cells: number
}
const root = (id: string) => `datasets/${encodeURIComponent(id)}/exports`

export const getExportOptions = (id: string, version: string, signal: AbortSignal) =>
  request<ExportCapabilities>(`${root(id)}?${new URLSearchParams({ version_id: version })}`, { signal })

export async function exportArtifact(id: string, path: string, query: URLSearchParams, signal: AbortSignal) {
  const response = await requestResponse(`${root(id)}/${path}?${query}`, { signal })
  const filename = response.headers.get('Content-Disposition')?.match(/filename="([a-zA-Z0-9_.-]+)"/)?.[1]
  if (!filename) throw new Error('The download response is missing its filename.')
  return { filename, blob: await response.blob() }
}
