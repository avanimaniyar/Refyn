import type { DisplayValue, ExplorerColumn } from './exploration'
import { ImportRequestError, request } from './imports'

export type Method = 'iqr' | 'zscore'
export type Severity = 'high' | 'medium' | 'low' | 'informational'
type Versioned = { dataset_id: string; version_id: string }

export type Issue = {
  id: string; category: string; subtype: string; title: string; column_ids: string[]
  affected: number; applicable: number; percent: number | null; severity: Severity; priority?: Severity
  rule: string; explanation: string; scores: boolean; counts: Record<string, number>; recommendation_ids: string[]
}

export type Recommendation = {
  id: string; issue_id: string; action: string; family: string; column_ids: string[]
  estimated_affected: number | null; rationale: string; preconditions: string; risks: string; alternatives: string
}

export type Assessment = Versioned & {
  score: number | null; methodology_version: string; explanation: string
  issues: Issue[]; columns: ExplorerColumn[]
  dimensions: {
    key: string; score: number | null; applicable: boolean; unavailable_reason: string | null
    weight: number; effective_weight: number
    numerator: number; denominator: number; explanation: string; excluded_checks: string[]
    rules: { id: string; description: string; numerator: number; denominator: number }[]
  }[]
  physical_missing_cells?: number; policy_missing_cells?: number
  missing_cells: number; missing_percent: number | null; missing_like: number; empty_strings: number
  whitespace_only: number; placeholder_tokens: number; duplicate_excess: number; duplicate_groups: number
  duplicate_group_rows: number
}

export type IssueDetail = Versioned & {
  issue: Issue; recommendations: Recommendation[]
  examples: { row_id: string; position: number; values: { column_id: string; value: DisplayValue }[] }[]
}

type Outlier = {
  column_id: string; method: Method; threshold: number; applicable: boolean; observations: number
  excluded: number; flagged: number | null; percent: number | null; lower: number | null
  upper: number | null; reason: string | null; issue_id: string | null
}

async function read<T extends Versioned>(id: string, version: string, path: string, signal: AbortSignal, extra = '') {
  const data = await request<T>(`datasets/${id}/${path}?version_id=${version}${extra}`, { signal })
  if (data.dataset_id !== id || data.version_id !== version) {
    throw new ImportRequestError('The active version changed. Reload the workspace.', 409)
  }
  return data
}

export const getQuality = (id: string, version: string, signal: AbortSignal) =>
  read<Assessment>(id, version, 'quality', signal)
export const getIssue = (id: string, version: string, issue: string, signal: AbortSignal) =>
  read<IssueDetail>(id, version, `quality/issues/${encodeURIComponent(issue)}`, signal)
export const getRecommendations = (id: string, version: string, signal: AbortSignal) =>
  read<Versioned & { recommendations: Recommendation[] }>(id, version, 'recommendations', signal)
export const getOutliers = (id: string, version: string, method: Method, signal: AbortSignal) =>
  read<Versioned & { method: Method; columns: Outlier[] }>(id, version, 'quality/outliers', signal, `&method=${method}`)
