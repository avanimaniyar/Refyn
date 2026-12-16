import { useCallback, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Dataset } from './api/imports'
import { getIssue, getOutliers, getQuality, getRecommendations } from './api/quality'
import type { Assessment, Issue, Method, Recommendation, Severity } from './api/quality'
import { ValueLabel } from './exploration/Inspector'
import { ValidationPanel } from './QualityTools'
import { count, percent, scoreText } from './exploration/Overview'
import { useResource } from './exploration/resources'
import { Button, Dialog, Select } from './ui/controls'
import { formatMagnitude } from './ui/numbers'
import { ErrorState, LoadingState, Table } from './ui/presentation'

type Target = { id: string; version: string; refresh: () => void }
type Inspect = (issue: string) => void
type Scope = (columns: string[]) => string

function Feedback({ loading, error, retry, label }: {
  loading: boolean; error?: Error; retry: () => void; label: string
}) {
  if (loading) return <div role="status"><LoadingState>Loading {label}…</LoadingState></div>
  if (error) return <div className="profile-feedback"><ErrorState>{error.message}</ErrorState>
    <Button variant="outline" onClick={retry}>Retry {label}</Button></div>
  return null
}

const treatmentOperations: Record<string, string> = {
  missingness_policy: 'set_missing_policy', median_imputation: 'fill_missing', missing_values: 'fill_missing', deduplication: 'remove_duplicates',
  trim: 'clean_text', text_standardization: 'clean_text', category_mapping: 'map_categories',
  type_review: 'convert_type', date_format: 'parse_format_date', outlier_review: 'treat_outliers',
}

function TreatmentLink({ issue, advice, target }: { issue: Issue; advice: Recommendation; target: Target }) {
  const operation = issue.subtype === 'missing_like' ? 'convert_placeholders' : treatmentOperations[advice.family]
  if (!operation) return null
  const params = new URLSearchParams({ operation, version: target.version })
  if (advice.column_ids[0]) params.set('column', advice.column_ids[0])
  if (issue.subtype === 'iqr' || issue.subtype === 'zscore') params.set('method', issue.subtype)
  return <Link className="button button--outline" to={`/workspace/clean?${params}`}>Configure treatment</Link>
}

function RecommendationInfo({ item, scope, shared = false }: {
  item: Recommendation; scope: Scope; shared?: boolean
}) {
  return <><p>{scope(item.column_ids)}{!shared && (item.estimated_affected === null
      ? ' · Scope unavailable' : ` · ${count.format(item.estimated_affected)} affected`)}</p>
    <p>{item.rationale}</p>
    <dl className="quality-notes">
      <div><dt>Preconditions</dt><dd>{item.preconditions}</dd></div>
      <div><dt>Risk</dt><dd>{item.risks}</dd></div>
      <div><dt>Alternatives</dt><dd>{item.alternatives}</dd></div>
    </dl>
  </>
}

function IssueDialog({ target, issue, scope, close }: {
  target: Target; issue: string; scope: Scope; close: () => void
}) {
  const { id, version, refresh } = target
  const load = useCallback((signal: AbortSignal) => getIssue(id, version, issue, signal), [id, version, issue])
  const result = useResource(load, refresh)
  const detail = result.data
  return <Dialog open wide onOpenChange={open => { if (!open) close() }}
    title={detail?.issue.title ?? 'Issue evidence'} description={detail?.issue.explanation ?? 'Inspect evidence from the active version.'}>
    <div className="quality-dialog">
      <Feedback {...result} label="issue evidence" />
      {detail && <>
        <div className="quality-evidence-summary">
          <p>{scope(detail.issue.column_ids)} · {detail.issue.priority ?? detail.issue.severity} priority</p>
          <p>{count.format(detail.issue.affected)} of {count.format(detail.issue.applicable)} · {percent(detail.issue.percent)} · {detail.issue.scores ? 'Contributes to score' : 'Review only'}</p>
          <p>Rule <code>{detail.issue.rule}</code></p>
          {Object.entries(detail.issue.counts).map(([name, total]) => <p key={name}>{name.replaceAll('_', ' ')} · {count.format(total)}</p>)}
        </div>
        <section aria-labelledby="quality-evidence-heading">
          <div className="quality-heading">
            <h3 id="quality-evidence-heading">Evidence</h3>
            <Link className="button button--outline" to={`/workspace/data-explorer?issue=${issue}&version=${version}`}>View in Data Explorer</Link>
          </div>
          <p>Row numbers show positions in this version before Explorer sorting or filtering.</p>
          {detail.examples.length > 0 && <>
            <Table caption="Stored examples (up to 10)">
              <thead><tr><th scope="col">Version row</th><th scope="col">Stored values</th></tr></thead>
              <tbody>{detail.examples.map(example => <tr key={example.row_id}>
                <th scope="row">{count.format(example.position)}</th>
                <td>{example.values.map(({ column_id, value }) => <div key={column_id}>{scope([column_id])} · <ValueLabel value={value} /></div>)}</td>
              </tr>)}</tbody>
            </Table>
            <details>
              <summary>Technical row references</summary>
              <dl className="quality-row-references">{detail.examples.map(example => <div key={example.row_id}>
                <dt>Row {count.format(example.position)}</dt><dd><code>{example.row_id}</code></dd>
              </div>)}</dl>
            </details>
          </>}
        </section>
        {detail.recommendations.map(item => <section key={item.id}>
          <h3>Recommendation</h3>
          <h4>{item.action}</h4>
          <RecommendationInfo item={item} scope={scope} />
          <TreatmentLink issue={detail.issue} advice={item} target={target} />
        </section>)}
      </>}
    </div>
  </Dialog>
}



function Bounds({ lower, upper }: { lower: number | null; upper: number | null }) {
  return <>
    <span>{formatMagnitude(lower)} to {formatMagnitude(upper)}</span>
    <details>
      <summary>Exact bounds</summary>
      <dl><div><dt>Lower</dt><dd><code>{lower ?? 'Unavailable'}</code></dd></div>
        <div><dt>Upper</dt><dd><code>{upper ?? 'Unavailable'}</code></dd></div></dl>
    </details>
  </>
}

function OutlierSection({ target, scope, inspect }: { target: Target; scope: Scope; inspect: Inspect }) {
  const [method, setMethod] = useState<Method>('iqr')
  const { id, version, refresh } = target
  const load = useCallback((signal: AbortSignal) => getOutliers(id, version, method, signal), [id, version, method])
  const result = useResource(load, refresh)
  return <section className="quality-section" aria-labelledby="outlier-heading">
    <div className="quality-heading"><h2 id="outlier-heading">Potential outliers</h2>
      <Select label="Method" value={method} onChange={event => setMethod(event.target.value as Method)}>
        <option value="iqr">IQR</option><option value="zscore">Z-score</option>
      </Select></div>
    <p>Statistical extremes can be valid observations. Review them in context. They carry no score weight.</p>
    <p>{method === 'iqr' ? 'Strictly outside the 1.5 × IQR fences using linear quartiles.' : 'Absolute Z-score greater than 3 using population standard deviation.'}</p>
    <Feedback {...result} label="outlier assessment" />
    {result.data && (result.data.columns.length ? <Table caption="Outlier assessment by numerical column">
      <thead><tr><th scope="col">Column</th><th scope="col">Finite / excluded</th><th scope="col">Flagged</th><th scope="col">Bounds or status</th><th scope="col">Evidence</th></tr></thead>
      <tbody>{result.data.columns.map(row => <tr key={row.column_id}><th scope="row">{scope([row.column_id])}</th>
        <td>{count.format(row.observations)} / {count.format(row.excluded)}</td>
        <td>{row.flagged === null ? 'Unavailable' : `${count.format(row.flagged)} · ${percent(row.percent)}`}</td>
        <td>{row.reason ?? <Bounds lower={row.lower} upper={row.upper} />}</td>
        <td>{row.issue_id && <Button variant="outline" onClick={() => inspect(row.issue_id!)} aria-label={`Inspect outliers in ${scope([row.column_id])}`}>Inspect</Button>}</td>
      </tr>)}</tbody>
    </Table> : <p>No numerical columns in this version.</p>)}
  </section>
}

function groupRecommendations(recommendations: Recommendation[]) {
  const groups = new Map<string, Recommendation[]>()
  for (const item of recommendations) {
    const key = item.family === 'outlier_review'
      ? JSON.stringify([item.family, item.column_ids, item.action, item.preconditions, item.risks, item.alternatives])
      : item.id
    const group = groups.get(key)
    if (group) group.push(item)
    else groups.set(key, [item])
  }
  return [...groups.values()]
}

function RecommendationsSection({ target, scope, issues, inspect }: {
  target: Target; scope: Scope; issues: Issue[]; inspect: Inspect
}) {
  const { id, version, refresh } = target
  const load = useCallback((signal: AbortSignal) => getRecommendations(id, version, signal), [id, version])
  const result = useResource(load, refresh)
  const findings = new Map(issues.map(issue => [issue.id, issue]))
  return <section className="quality-section" aria-labelledby="recommendations-heading">
    <h2 id="recommendations-heading">Recommendations</h2>
    <p>These recommendations are advisory. Consider them in the context of your source and analysis goals.</p>
    <Feedback {...result} label="recommendations" />
    {result.data && (result.data.recommendations.length ? <div className="quality-list" aria-label="Recommended actions">
      {groupRecommendations(result.data.recommendations).map(group => {
        const [item] = group
        const shared = group.length > 1
        const advice = shared ? { ...item, rationale: 'Both methods flag values worth inspecting in context.' } : item
        return <details key={item.id}>
          <summary>{item.action} · {scope(item.column_ids)}</summary>
          <div><RecommendationInfo item={advice} scope={scope} shared={shared} />
            {shared && <p>Each method has its own evidence. Flagged rows may overlap.</p>}
            <div className="quality-recommendation-links">{group.map(finding =>
              <Button key={finding.id} variant="outline" onClick={() => inspect(finding.issue_id)}>
                Inspect {findings.get(finding.issue_id)?.title}
                {shared && finding.estimated_affected !== null && ` · ${count.format(finding.estimated_affected)} flagged`}
              </Button>)}
              {!shared && findings.get(item.issue_id) && <TreatmentLink issue={findings.get(item.issue_id)!} advice={item} target={target} />}
            </div>
          </div>
        </details>
      })}
    </div> : <p>No recommendations for this version.</p>)}
  </section>
}

function ScoreSection({ data }: { data: Assessment }) {
  const evaluated = data.dimensions.filter(dimension => dimension.applicable)
  return <section className="quality-section quality-assessment" aria-labelledby="score-heading">
    <div className="quality-score-panel">
      <h2 id="score-heading">Structural quality score</h2>
      {data.score === null ? <p className="quality-score">Unavailable</p>
        : <div className="quality-score-ring" role="meter" aria-label="Structural quality score"
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={data.score} aria-valuetext={`${scoreText(data.score)} out of 100`}>
          <svg viewBox="0 0 100 100" aria-hidden="true">
            <circle cx="50" cy="50" r="44" className="quality-ring-track" />
            <circle cx="50" cy="50" r="44" className="quality-ring-value" pathLength="100"
              strokeDasharray={`${data.score} 100`} transform="rotate(-90 50 50)" />
          </svg>
          <span className="quality-score">{scoreText(data.score)} <small>/ 100</small></span>
        </div>}
      <p><strong>{evaluated.length} of {data.dimensions.length} dimensions evaluated</strong></p>
      <p>{evaluated.length > 0
        ? `Effective weights: ${evaluated.map(dimension => `${dimension.key} ${percent(dimension.effective_weight)}`).join(', ')}.`
        : 'No dimension has an effective weight.'}</p>
      <p>{data.explanation}</p>
      <details><summary>Scoring methodology</summary>
        <p>{data.methodology_version}. Each dimension is 100 × passing checks ÷ applicable checks. The weighted mean redistributes the weights of dimensions with no applicable checks across the available dimensions. No applicable dimensions means the structural quality score is unavailable.</p>
        <p>High priority starts at 20% and medium at 5% for scored findings. Review findings can also rank highly. Conversion, mixed type, ambiguous date, variant and policy findings receive a 1.5x share multiplier for priority only. The score does not establish analytical readiness. Counts can overlap across rule groups.</p>
      </details>
    </div>
    <div className="quality-breakdown">
      <h2>Quality dimensions</h2>
      <div className="quality-dimensions">
        {data.dimensions.map(dimension => <article key={dimension.key}>
          <div className="quality-heading"><h3>{dimension.key}</h3><strong>{scoreText(dimension.score)}</strong></div>
          {dimension.score !== null && <meter aria-label={`${dimension.key} score`} min={0} max={100} value={dimension.score} />}
          {dimension.applicable
            ? <p>{count.format(dimension.numerator)} / {count.format(dimension.denominator)} checks passed</p>
            : <p>No applicable checks. {dimension.unavailable_reason}</p>}
          <p>{percent(dimension.effective_weight)} effective weight · {percent(dimension.weight)} original</p>
          <details><summary>Rule details</summary><p>{dimension.explanation}</p>
            <p>Excluded checks include {dimension.excluded_checks.join(' ')}</p></details>
        </article>)}
      </div>
    </div>
  </section>
}

function AssessmentView({ data, target }: { data: Assessment; target: Target }) {
  const [priority, setPriority] = useState<Severity | ''>('')
  const [selected, setSelected] = useState<string>()
  const evidenceOpener = useRef<HTMLElement | null>(null)
  function inspect(issue: string) {
    evidenceOpener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setSelected(issue)
  }
  function closeEvidence() {
    setSelected(undefined)
    requestAnimationFrame(() => evidenceOpener.current?.focus())
  }
  const columns = new Map(data.columns.map(column => [column.id, column.name]))
  const scope: Scope = ids => ids.length ? ids.map(id => columns.get(id) ?? id).join(', ') : 'Full dataset'
  const issues = data.issues.filter(issue => !priority || (issue.priority ?? issue.severity) === priority)
  return <>
    <ScoreSection data={data} />
    <ValidationPanel columns={data.columns} target={{ dataset_id: target.id, version_id: target.version }} />
    <section className="quality-section" aria-labelledby="issues-heading">
      <div className="quality-heading"><h2 id="issues-heading">Detected issues <small>{count.format(data.issues.length)} groups</small></h2>
        <Select label="Priority" value={priority} onChange={event => setPriority(event.target.value as Severity | '')}>
          <option value="">All priorities</option><option value="high">High</option><option value="medium">Medium</option>
          <option value="low">Low</option><option value="informational">Informational</option>
        </Select></div>
      <p>{count.format(data.missing_cells)} missing cells ({percent(data.missing_percent)}) · {count.format(data.missing_like)} missing-like text ({data.empty_strings} empty, {data.whitespace_only} whitespace-only, {data.placeholder_tokens} placeholder) · {count.format(data.duplicate_excess)} excess duplicates in {count.format(data.duplicate_groups)} groups ({count.format(data.duplicate_group_rows)} member rows)</p>
      {!!data.policy_missing_cells && <p>{count.format(data.physical_missing_cells ?? 0)} null or absent · {count.format(data.policy_missing_cells)} excluded by policy</p>}
      {issues.length ? <div className="quality-issues"><Table caption="Issue groups">
        <thead><tr><th scope="col">Issue</th><th scope="col">Scope</th><th scope="col">Priority</th><th scope="col">Affected</th><th scope="col">Frequency</th></tr></thead>
        <tbody>{issues.map(issue => <tr key={issue.id}><th scope="row"><button type="button" className="profile-link" onClick={() => inspect(issue.id)}>{issue.title}</button></th>
          <td>{scope(issue.column_ids)}</td><td className="quality-severity" data-severity={issue.priority ?? issue.severity}>{issue.priority ?? issue.severity}</td>
          <td>{count.format(issue.affected)} / {count.format(issue.applicable)}</td><td>{percent(issue.percent)}</td></tr>)}</tbody>
      </Table></div> : <p>No issues match this priority.</p>}
    </section>
    <OutlierSection target={target} scope={scope} inspect={inspect} />
    <RecommendationsSection target={target} scope={scope} issues={data.issues} inspect={inspect} />
    {selected && <IssueDialog target={target} issue={selected} scope={scope} close={closeEvidence} />}
  </>
}

export function Quality({ dataset, refresh }: { dataset: Dataset; refresh: () => void }) {
  const id = dataset.id
  const version = dataset.active_version.id
  const load = useCallback((signal: AbortSignal) => getQuality(id, version, signal), [id, version])
  const result = useResource(load, refresh)
  return <div className="quality-workspace">
    <p>Review structural quality checks, potential anomalies and suggested actions for {dataset.active_version.number}.</p>
    <Feedback {...result} label="quality assessment" />
    {result.data && <AssessmentView key={version} data={result.data} target={{ id, version, refresh }} />}
  </div>
}
