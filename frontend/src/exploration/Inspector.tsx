import { TypeEvidence } from './TypeEvidence'
import { Link } from 'react-router-dom'
import { useCallback, useEffect, useRef } from 'react'
import { PanelRightClose, X } from 'lucide-react'
import { getColumnProfile } from '../api/exploration'
import type { Bin, ColumnProfile, DisplayValue, NumericStats } from '../api/exploration'
import type { Dataset } from '../api/imports'
import { Button } from '../ui/controls'
import { ErrorState, LoadingState } from '../ui/presentation'
import { amount, count, percent } from './Overview'
import { useResource } from './resources'

const specialValues = {
  null: 'Null', absent: 'Absent field', empty: 'Empty text', whitespace: 'Whitespace only', nonfinite: 'Non-finite',
} as const

export function ValueLabel({ value }: { value: DisplayValue }) {
  if (value.kind in specialValues) {
    const label = specialValues[value.kind as keyof typeof specialValues]
    return <span className="explorer-placeholder">{label}{value.kind === 'nonfinite' && value.text ? ` (${value.text})` : ''}</span>
  }
  return <>{value.text}{value.truncated ? '…' : ''}</>
}

function Distribution({ title, bins }: { title: string; bins: Bin[] }) {
  if (!bins.length) return null
  const maximum = Math.max(1, ...bins.map(bin => bin.count))
  return <section className="column-distribution">
    <h4>{title}</h4>
    <ol>{bins.map((bin, index) => <li key={index}>
      <span>{bin.label}</span><strong>{count.format(bin.count)}</strong>
      <div className="distribution-track" aria-hidden="true">
        <span style={{ width: `${100 * bin.count / maximum}%` }} />
      </div>
    </li>)}</ol>
  </section>
}

function Metrics({ values }: { values: [string, string][] }) {
  return <dl className="inspector-metrics">{values.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
}

function Numerical({ stats }: { stats: NumericStats }) {
  return <section>
    <h4>Numerical summary</h4>
    <Metrics values={[
      ['Valid numerical', count.format(stats.valid)], ['Invalid numerical', count.format(stats.invalid)],
      ['Mean', amount(stats.mean)], ['Median', amount(stats.median)],
      ['Minimum', amount(stats.minimum)], ['Maximum', amount(stats.maximum)], ['Range', amount(stats.range)],
      ['First quartile', amount(stats.q1)], ['Third quartile', amount(stats.q3)], ['Interquartile range', amount(stats.iqr)],
      ['Sample variance (ddof=1)', amount(stats.sample_variance)],
      ['Sample standard deviation (ddof=1)', amount(stats.sample_standard_deviation)],
    ]} />
    {stats.modes.length > 0 && <p>Modes ({stats.mode_count} at frequency {stats.mode_frequency}) · {stats.modes.map(amount).join(', ')}
      {stats.mode_count > stats.modes.length ? ' …' : ''}</p>}
    {stats.note && <p>{stats.note}</p>}
    <Distribution title="Histogram" bins={stats.histogram} />
  </section>
}

function ColumnDetails({ data }: { data: ColumnProfile }) {
  const { column, numeric, temporal, text } = data
  const max = Math.max(1, ...data.top_values.map(item => item.count))
  return <>
    <p>{column.logical_type} · {column.type_source === 'confirmed' ? 'Confirmed conversion' : 'Inferred type'} · Stored as {column.storage_dtype}</p>
    <TypeEvidence column={column} />
    <p>{column.physical_missing ?? column.missing} null or absent · {column.policy_missing ?? 0} excluded by policy</p>
    {column.readiness && <section><h4>Readiness by use</h4>
      {Object.entries(column.readiness).map(([use, note]) => <p key={use}><strong>{use}</strong> &middot; {note}</p>)}
    </section>}
    <Link to={'/workspace/transform?' + new URLSearchParams({ operation: 'derive_column', column: column.id, version: data.version_id })}>Create feature</Link>
    <Link to={'/workspace/clean?' + new URLSearchParams({ operation: 'group_impute', column: column.id, version: data.version_id })}>Fill by group</Link>
    <Link to={'/workspace/clean?' + new URLSearchParams({ operation: 'set_missing_policy', column: column.id, version: data.version_id })}>
      Edit analytical missingness policy
    </Link>
    <Metrics values={[
      ['Non-missing', count.format(column.non_missing)], ['Missing', count.format(column.missing)],
      ['Distinct', count.format(column.distinct)], ['Completeness', percent(column.completeness_percent)],
      ['Uniqueness', percent(column.uniqueness_percent)], ['Missing-like text', count.format(column.missing_like_text)],
      ['Non-finite', count.format(column.non_finite)],
    ]} />
    {numeric && <Numerical stats={numeric} />}
    {temporal && <section>
      <h4>Date and time summary</h4>
      <Metrics values={[
        ['Valid', count.format(temporal.valid)], ['Invalid or ambiguous', count.format(temporal.invalid)],
        ['Earliest', temporal.earliest ?? 'Unavailable'], ['Latest', temporal.latest ?? 'Unavailable'],
      ]} />
      {temporal.note && <p>{temporal.note}</p>}
      <Distribution title="Calendar distribution" bins={temporal.distribution} />
    </section>}
    {text && <section>
      <h4>Text length</h4>
      <Metrics values={[
        ['Text values', count.format(text.count)], ['Shortest', amount(text.minimum_length)],
        ['Longest', amount(text.maximum_length)], ['Mean length', amount(text.mean_length)],
      ]} />
    </section>}
    {data.top_values.length > 0 && <section className="column-distribution">
      <h4>Top values</h4>
      <p>Percentages use non-missing values.</p>
      <ol>{data.top_values.map(({ value, count: total, percent: share }, index) =>
        <li key={index}>
          <span><ValueLabel value={value} /> <small>({value.kind})</small></span>
          <strong>{count.format(total)} · {percent(share)}</strong>
          <div className="distribution-track" aria-hidden="true"><span style={{ width: `${100 * total / max}%` }} /></div>
        </li>)}</ol>
      {!!data.remaining_distinct && <p>Other values · {count.format(data.remaining_distinct)} distinct, {count.format(data.remaining_count)} observations</p>}
    </section>}
  </>
}

export function Inspector({ dataset, columnId, refresh, collapse, close }: {
  dataset: Dataset; columnId: string; refresh: () => void; collapse: () => void; close: () => void
}) {
  const id = dataset.id
  const version = dataset.active_version.id
  const load = useCallback((signal: AbortSignal) => getColumnProfile({ id, active_version: { id: version } }, columnId, signal),
    [id, version, columnId])
  const { data, error, loading, retry } = useResource(load, refresh)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    const narrow = window.matchMedia?.('(max-width: 47.99rem)').matches
    heading.current?.focus({ preventScroll: !narrow })
  }, [columnId])
  return <aside className="column-inspector" aria-label="Column inspector">
    <div className="inspector-header">
      <div><p className="eyebrow">Column inspector</p><h3 ref={heading} tabIndex={-1}>{data?.column.name ?? 'Column details'}</h3></div>
      <div className="inspector-actions">
        <Button variant="quiet" aria-label="Collapse column inspector" title="Collapse inspector" onClick={collapse}><PanelRightClose size={16} aria-hidden="true" /></Button>
        <Button variant="quiet" aria-label="Close column inspector" title="Close inspector" onClick={close}><X size={16} aria-hidden="true" /></Button>
      </div>
    </div>
    {loading && <div role="status"><LoadingState>Loading column profile…</LoadingState></div>}
    {error && <div className="profile-feedback"><ErrorState>{error.message}</ErrorState><Button variant="outline" onClick={retry}>Retry column profile</Button></div>}
    {data && <ColumnDetails data={data} />}
  </aside>
}
