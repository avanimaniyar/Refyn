import { TypeEvidence } from './TypeEvidence'
import { useCallback } from 'react'
import { Link } from 'react-router-dom'
import { Info } from 'lucide-react'
import { getProfile } from '../api/exploration'
import { getQuality } from '../api/quality'
import type { Assessment } from '../api/quality'
import type { Dataset } from '../api/imports'
import { formatFileSize } from '../ImportWorkflow'
import { ErrorState, LoadingState, Table } from '../ui/presentation'
import { Button, Tooltip } from '../ui/controls'
import { useResource } from './resources'

export const count = new Intl.NumberFormat()
const decimal = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 7 })
export const amount = (value: number | null) => value === null ? 'Unavailable' : decimal.format(value)
const percentage = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })
export const scoreText = (value: number | null) => value === null ? 'Unavailable' : percentage.format(value)
export const percent = (value: number | null) => value === null ? 'Unavailable' : `${percentage.format(value)}%`

function OverviewQuality({ load, refresh }: { load: (signal: AbortSignal) => Promise<Assessment>; refresh: () => void }) {
  const { data, error, loading, retry } = useResource(load, refresh)
  return <section className="quality-overview" aria-label="Structural quality summary">
    <div><h2>Structural quality</h2>
      {loading && <p role="status">Loading quality assessment…</p>}
      {error && <div><p>{error.message}</p><Button variant="outline" onClick={retry}>Retry quality</Button></div>}
      {data && <p><strong>{scoreText(data.score)}{data.score !== null && ' / 100'}</strong> · {count.format(data.issues.length)} {data.issues.length === 1 ? 'issue group' : 'issue groups'}</p>}
    </div>
    <Link className="button button--outline" to="/workspace/data-quality">View Data Quality</Link>
  </section>
}

export function Overview({ dataset, refresh }: { dataset: Dataset; refresh: () => void }) {
  const id = dataset.id
  const version = dataset.active_version.id
  const load = useCallback((signal: AbortSignal) => getProfile({ id, active_version: { id: version } }, signal), [id, version])
  const { data, error, loading, retry } = useResource(load, refresh)

  const loadQuality = useCallback((signal: AbortSignal) => getQuality(id, version, signal), [id, version])

  const missingLike = data?.column_summaries.reduce((total, column) => total + column.missing_like_text, 0) ?? 0

  return <section aria-label="Imported dataset" className="profile-overview">
    <div className="profile-context">
      <div><h2>{dataset.display_name ?? dataset.filename}</h2><p>{dataset.lineage ? 'Derived \u00b7 ' + dataset.lineage.kind : dataset.format.toUpperCase()} · {dataset.active_version.number} · Original preserved</p></div>
      <Link className="button button--outline" to="/">Import another dataset</Link>
    </div>
    {loading && <div role="status"><LoadingState>Calculating dataset profile…</LoadingState></div>}
    {error && <div className="profile-feedback"><ErrorState>{error.message}</ErrorState>
      <Button variant="outline" onClick={retry}>Retry profile</Button></div>}
    {data && <>
      <OverviewQuality load={loadQuality} refresh={refresh} />
      <dl className="profile-metrics">
        <div><dt>Rows</dt><dd>{count.format(data.rows)}</dd></div>
        <div><dt>Columns</dt><dd>{count.format(data.columns)}</dd></div>
        <div><dt title="Missing includes null, absent fields, and text excluded by a column policy.">Missing cells</dt><dd>{count.format(data.missing_cells)} <small>{percent(data.missing_percent)}</small></dd></div>
        {missingLike > 0 && <div><dt>Missing-like text</dt><dd>{count.format(missingLike)}</dd></div>}
        <div><dt>{dataset.lineage ? 'Original snapshot' : 'Source file size'}</dt><dd>{formatFileSize(data.source_bytes)}</dd></div>
        <div>
          <dt>
            Exact duplicate rows
            <Tooltip label="Rows beyond the first occurrence of each exact match. A group of three contributes two excess rows.">
              <button type="button" className="profile-metric-info" aria-label="How exact duplicate rows are counted"><Info size={14} aria-hidden="true" /></button>
            </Tooltip>
          </dt>
          <dd>{count.format(data.duplicate_excess)}</dd>
        </div>
      </dl>
      {missingLike > 0 && <p className="profile-context-note">
        Missing cells are null or absent. Missing-like text includes empty or whitespace-only values and tokens such as NA.
      </p>}
      {!!data.policy_missing_cells && <p>{count.format(data.physical_missing_cells ?? 0)} null or absent · {count.format(data.policy_missing_cells)} excluded by policy</p>}
      <p className="profile-context-note">{count.format(data.total_cells)} total cells · {count.format(data.non_missing_cells)} non-missing · {count.format(data.duplicate_group_rows)} {data.duplicate_group_rows === 1 ? 'row' : 'rows'} in {count.format(data.duplicate_groups)} duplicate {data.duplicate_groups === 1 ? 'group' : 'groups'} · {formatFileSize(data.snapshot_bytes)} version snapshot</p>
      <section aria-labelledby="distribution-heading" className="profile-types">
        <h2 id="distribution-heading">Logical data types</h2>
        {data.columns ? <ul>{Object.entries(data.type_distribution).map(([type, total]) =>
          <li key={type}>
            <span>{type}</span><strong>{count.format(total)}</strong>
            <span className="profile-type-track" aria-hidden="true"><span style={{ width: `${total / data.columns * 100}%` }} /></span>
          </li>)}</ul> : <p>No columns in this version.</p>}
      </section>
      {data.column_summaries.length > 0 && <Table caption="Column summary" scrollClassName="explorer-scroll">
        <thead><tr><th scope="col">Column</th><th scope="col">Logical type</th>
          <th scope="col" className="explorer-number">Missing</th>
          <th scope="col" className="explorer-number">Distinct</th>
          <th scope="col" className="explorer-number">Completeness</th></tr></thead>
        <tbody>{data.column_summaries.map(column => <tr key={column.id}>
          <th scope="row"><Link className="profile-link" to={`/workspace/data-explorer?column=${column.id}`}>{column.name}</Link></th>
          <td>{column.logical_type}<TypeEvidence column={column} /></td>
          <td className="explorer-number">{count.format(column.missing)}</td>
          <td className="explorer-number">{count.format(column.distinct)}</td>
          <td className="explorer-number">
            <span className="profile-completeness">
              {column.completeness_percent !== null && <span className="profile-completeness-track" aria-hidden="true">
                <span style={{ width: `${column.completeness_percent}%` }} />
              </span>}
              {percent(column.completeness_percent)}
            </span>
          </td>
        </tr>)}</tbody>
      </Table>}
    </>}
  </section>
}
