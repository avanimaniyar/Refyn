import { useCallback } from 'react'
import type { ReactNode } from 'react'
import { readAnalytics } from '../api/analytics'
import type { AnalyticsTarget, Category, Coverage } from '../api/analytics'
import type { ExplorerColumn } from '../api/exploration'
import { useResource } from '../exploration/resources'
import { Button, Select } from '../ui/controls'
import { formatMagnitude } from '../ui/numbers'
import { ErrorState, LoadingState } from '../ui/presentation'

type Versioned = { dataset_id: string; version_id: string }
export type Context = AnalyticsTarget & { refresh: () => void }
export const number = formatMagnitude
export const percentage = (value: number | null) => value === null ? 'Unavailable' : `${number(value)}%`

export function ExactNumber({ value, percent = false }: { value: number | null; percent?: boolean }) {
  const formatted = percent ? percentage(value) : number(value)
  if (value === null) return formatted
  const exact = String(value) + (percent ? '%' : '')
  return exact === formatted ? formatted : <details className="analytics-exact">
    <summary title="Show exact value">{formatted}</summary><code>{exact}</code>
  </details>
}

export function useAnalytics<T extends Versioned>({ id, version, refresh }: Context, path: string, query = '') {
  const load = useCallback((signal: AbortSignal) => readAnalytics<T>({ id, version }, path, new URLSearchParams(query), signal),
    [id, version, path, query])
  return useResource(load, refresh)
}

export function Result({ loading, error, retry, children }: {
  loading: boolean; error?: Error; retry: () => void; children: ReactNode
}) {
  if (loading) return <div role="status"><LoadingState>Calculating analytics…</LoadingState></div>
  if (error) return <div className="analytics-controls"><ErrorState>{error.message}</ErrorState><Button variant="outline" onClick={retry}>Retry analytics</Button></div>
  return children
}

export function ColumnSelect({ label, columns, value, change, optional }: {
  label: string; columns: ExplorerColumn[]; value: string; change: (value: string) => void; optional?: string
}) {
  return <Select label={label} title={columns.find(column => column.id === value)?.name ?? optional} value={value} onChange={event => change(event.target.value)}>
    {optional && <option value="">{optional}</option>}
    {columns.map(column => <option key={column.id} value={column.id}>{column.name}</option>)}
  </Select>
}

export function CoverageNote({ coverage, label = 'Observations' }: { coverage: Coverage; label?: string }) {
  return <p className="analytics-coverage">
    {label} <strong>{number(coverage.valid)}</strong> valid of {number(coverage.total)} · {number(coverage.missing)} missing · {number(coverage.incompatible)} incompatible
  </p>
}

export function categoryName(category: Category) {
  if (category.kind === 'other') return 'Other (omitted categories)'
  if (category.kind === 'missing') return 'Missing (physical or policy)'
  const value = category.value
  if (!value) return 'Unavailable category'
  if (value.kind === 'empty') return 'Empty text'
  if (value.kind === 'whitespace') return 'Whitespace-only text'
  if (value.kind === 'text') return `“${value.text ?? ''}${value.truncated ? '…' : ''}”`
  return `${value.text ?? ''} (${value.kind})`
}
