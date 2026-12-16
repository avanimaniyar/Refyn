
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { getComparison, getHistoricalRows, getHistory, getVersion } from './api/history'
import type { Comparison, VersionRecord } from './api/history'
import { ImportRequestError } from './api/imports'
import type { Dataset, Version } from './api/imports'
import { applyPreview, createPreview, discardPreview, getOperations, getPreview } from './api/transformations'
import type { Operations, Preview } from './api/transformations'
import { useResource } from './exploration/resources'
import { StoredValue, TransformationReview, evidenceLabels } from './TransformationReview'
import type { MutationGate } from './Transform'
import { Button, Select, Tab, TabList, TabPanel, Tabs } from './ui/controls'
import { formatMagnitude } from './ui/numbers'
import { ErrorState, LoadingState, Table } from './ui/presentation'

type Context = { dataset: Dataset; refresh: () => void }
type Actions = Context & { gate: MutationGate; onCommit: (dataset: Dataset, base: string) => void }

function ReadState({ loading, error, retry, label, children }: {
  loading: boolean; error?: Error; retry: () => void; label: string; children: ReactNode
}) {
  if (loading) return <div role="status"><LoadingState>{label}</LoadingState></div>
  if (error) return <div className="history-actions"><ErrorState>{error.message}</ErrorState>
    <Button variant="outline" onClick={retry}>Retry</Button></div>
  return children
}

const metrics = [
  ['added_rows', 'Rows added'], ['removed_rows', 'Rows removed'], ['added_columns', 'Columns added'],
  ['removed_columns', 'Columns removed'], ['renamed_columns', 'Columns renamed'],
  ['modified_cells', 'Stored cells changed'], ['changed_types', 'Logical type changes'],
] as const

function ChangeList({ changes }: { changes: Comparison['changes'] }) {
  const visible = metrics.filter(([key]) => changes[key] > 0)
  const order = [changes.row_order_changed && 'Row order changed', changes.column_order_changed && 'Column order changed'].filter(Boolean)
  if (!visible.length && !order.length) return <p>No structural or stored-value differences.</p>
  return <ul className="history-changes">
    {visible.map(([key, label]) => <li key={key}>{label} <strong>{formatMagnitude(changes[key])}</strong></li>)}
    {order.map(label => <li key={String(label)}>{label}</li>)}
  </ul>
}

const parameterLabels: Record<string, string> = {
  column_id: 'Target column', column_ids: 'Columns', new_name: 'New name',
  source_version_id: 'Original version', row_ids: 'Selected observations', mode_row_id: 'Selected mode',
  source_row_id: 'Source category', allow_rounding: 'Allow rounding', target: 'Target type',
  allow_identifier_loss: 'Allow removal of leading zeros', allow_time_loss: 'Allow loss of time and timezone',
  failures: 'Failure policy', boolean_tokens: 'Boolean tokens', combine: 'Match conditions',
  keys: 'Sort keys', keep: 'Keep occurrence', missing: 'Missing values', match: 'Match',
}
const parameterValues: Record<string, string> = {
  zscore: 'Z-score', iqr: 'IQR', asc: 'Ascending', desc: 'Descending', dmy: 'DD/MM/YYYY', mdy: 'MM/DD/YYYY', iso: 'ISO',
}
function parameterLabel(key: string) {
  const words = key.replaceAll('_', ' ')
  return parameterLabels[key] ?? words.charAt(0).toUpperCase() + words.slice(1)
}

function displayParameter(value: unknown, names: Map<string, string>, field = ''): string {
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (typeof value === 'string') {
    if (['method', 'direction', 'format'].includes(field)) return parameterValues[value] ?? value.replaceAll('_', ' ')
    return /_ids?$/.test(field) ? names.get(value) ?? 'Technical reference' : value || 'Empty text'
  }
  if (Array.isArray(value)) return value.length ? value.map(item => displayParameter(item, names, field)).join('; ') : 'None'
  if (value && typeof value === 'object') return Object.entries(value)
    .map(([key, item]) => `${parameterLabel(key)}: ${displayParameter(item, names, key)}`).join(', ')
  return value === null ? 'Null' : String(value)
}

function RecordDetails({ record, versions }: { record: VersionRecord; versions: Version[] }) {
  const { transformation: operation, version, parameters } = record
  const names = new Map(versions.map(item => [item.id, item.number]))
  operation?.targets.forEach(item => names.set(item.column_id, item.before_name ?? item.after_name ?? 'Column'))
  const summary = Object.entries(operation?.summary ?? {}).filter(([, value]) => !Array.isArray(value))
  return <>
    <h3>{operation?.name ?? (record.operation === 'import' ? 'Import dataset' : record.operation)}</h3>
    <p>{operation?.category ?? 'Import'} · {new Date(version.created_at).toLocaleString()}</p>
    <p>{version.parent_version_id && <>{names.get(version.parent_version_id)} → </>}{version.number} · {formatMagnitude(version.row_count)} {version.row_count === 1 ? 'row' : 'rows'} · {formatMagnitude(version.column_count)} {version.column_count === 1 ? 'column' : 'columns'}</p>
    {!!operation?.targets.length && <ul className="history-changes" aria-label="Affected columns">
      {operation.targets.map(target => <li key={target.column_id}>
        {target.before_name ?? 'Added'}{target.before_name !== target.after_name && <> → {target.after_name ?? 'Removed'}</>}
        {target.logical_type && <> · {target.logical_type}</>}
      </li>)}</ul>}
    {Object.keys(parameters).length > 0 && <>
      <h4>Parameters</h4>
      <dl className="history-values">{Object.entries(parameters).map(([key, value]) =>
        <div key={key}><dt>{parameterLabel(key)}</dt><dd>{displayParameter(value, names, key)}</dd></div>)}</dl>
      <details><summary>Exact operation parameters</summary><pre>{JSON.stringify(parameters, null, 2)}</pre></details>
    </>}
    {operation && <>
      <details><summary>Statistical ledger</summary>
        {operation.impact?.length ? operation.impact.map((m,i) => <p key={i}>{m.metric} &middot; {m.before ?? 'unavailable'} to {m.after ?? 'unavailable'}</p>)
          : <p>Statistical evidence unavailable for this version.</p>}
        {Array.isArray(operation.summary?.Ledger) && <pre>{JSON.stringify(operation.summary.Ledger,null,2)}</pre>}
      </details>
      <h4>Changes</h4>
      <ChangeList changes={operation.changes} />
      {!!summary.length && <dl className="history-values">{summary.map(([key, value]) =>
        <div key={key}><dt>{key}</dt><dd>{displayParameter(value, names, key)}</dd></div>)}</dl>}
      {operation.warnings.map(warning => <p className="review-notice" data-tone="warning" key={warning}>{warning}</p>)}
    </>}
  </>
}

function HistoricalRows({ id, version, refresh }: { id: string; version: Version; refresh: () => void }) {
  const [page, setPage] = useState(1)
  const load = useCallback((signal: AbortSignal) => getHistoricalRows(id, version.id, page, signal), [id, version.id, page])
  const result = useResource(load, refresh)
  return <section aria-label="Historical snapshot">
    <h3>{version.number} snapshot</h3>
    <p>Read-only inspection. The active version stays in place.</p>
    <ReadState {...result} label="Loading snapshot…">
      {result.data && (result.data.total_rows === 0 ? <p>This version has no rows.</p> : <>
        <Table caption={`${version.number} snapshot rows`}>
          <thead><tr><th scope="col">Row</th>{result.data.columns.map(col => <th scope="col" key={col.id}>{col.name}</th>)}</tr></thead>
          <tbody>{result.data.rows.map((row, index) => <tr key={row.id}>
            <th scope="row">{(page - 1) * 25 + index + 1}</th>
            {row.cells.map((value, column) => <td key={result.data?.columns[column].id}><StoredValue value={value} /></td>)}
          </tr>)}</tbody>
        </Table>
        <div className="history-actions"><Button variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous page</Button>
          <span>Page {page}</span>
          <Button variant="outline" disabled={page * 25 >= result.data.total_rows} onClick={() => setPage(page + 1)}>Next page</Button></div>
      </>)}
    </ReadState>
  </section>
}

function RestoreControl({ dataset, refresh, gate, onCommit }: Actions) {
  const [localCandidate, setCandidate] = useState<{ preview: Preview; columns: Operations['columns'] } | null>()
  const { id, active_version: active } = dataset
  const load = useCallback(async (signal: AbortSignal) => {
    const target = { dataset_id: id, version_id: active.id }
    const preview = await getPreview(target, signal)
    if (preview?.operation.id !== 'restore_original') return null
    const options = await getOperations(target, signal)
    return { preview, columns: options.columns }
  }, [id, active.id])
  const recovered = useResource(load, refresh)
  const candidate = localCandidate === undefined ? recovered.data : localCandidate
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [expiredId, setExpiredId] = useState('')
  const preview = candidate?.preview
  useEffect(() => {
    if (!preview) return
    const timer = window.setTimeout(() => setExpiredId(preview.preview_id), Math.max(0, Date.parse(preview.expires_at) - Date.now()))
    return () => window.clearTimeout(timer)
  }, [preview])
  const target = { dataset_id: dataset.id, version_id: dataset.active_version.id }
  async function run(task: () => Promise<void>) {
    const release = gate.begin()
    if (!release) return
    setBusy(true)
    setError('')
    try {
      await task()
    } catch (failure) {
      if (failure instanceof ImportRequestError && [401, 404, 409].includes(failure.status)) {
        if (failure.code !== 'REDO_APPROVAL_REQUIRED') setCandidate(null)
        refresh()
      }
      setError(failure instanceof Error ? failure.message : 'Could not complete restoration.')
    } finally {
      setBusy(false)
      release()
    }
  }
  return <section className="transform-panel history-restore" aria-label="Restore original">
    <p>Create a new version with the original contents. You can undo the restoration.</p>
    {!candidate && <Button variant="outline" disabled={gate.busy} onClick={() => void run(async () => {
      const options = await getOperations(target, new AbortController().signal)
      const preview = await createPreview(target, 'restore_original', {})
      setCandidate({ preview, columns: options.columns })
    })}>Restore original</Button>}
    {busy && <div role="status"><LoadingState>Processing restoration…</LoadingState></div>}
    {error && <ErrorState>{error}</ErrorState>}
    {candidate && <TransformationReview preview={candidate.preview} columns={candidate.columns} busy={gate.busy} matches
      expired={expiredId === candidate.preview.preview_id}
      apply={approve => void run(async () => {
        const response = await applyPreview(target, candidate.preview.preview_id, approve)
        onCommit(response.dataset, target.version_id)
      })}
      discard={() => void run(async () => {
        await discardPreview(target, candidate.preview.preview_id)
        setCandidate(null)
      })} />}
  </section>
}

const score = (value: number | null) => value === null ? 'Unavailable' : `${formatMagnitude(value)}%`
function ComparisonTables({ result }: { result: Comparison }) {
  const { before, after, changes } = result
  const rows = [
    ['Rows', before.version.row_count, after.version.row_count],
    ['Columns', before.version.column_count, after.version.column_count],
    ['Null or absent cells', before.physical_missing_cells ?? before.missing_cells, after.physical_missing_cells ?? after.missing_cells],
    ['Excluded by policy', before.policy_missing_cells ?? 0, after.policy_missing_cells ?? 0],
    ['Missing-like values', before.missing_like, after.missing_like],
    ['Duplicate excess', before.duplicate_excess, after.duplicate_excess],
    ['Confirmed quality findings', before.confirmed_issues, after.confirmed_issues],
  ] as const
  function dimension(side: typeof before.dimensions[number] | undefined) {
    if (!side) return 'Unavailable'
    if (!side.applicable) return side.unavailable_reason ?? 'Unavailable'
    return <>
      <strong>{score(side.score)}</strong><div className="history-coverage">{formatMagnitude(side.denominator)} {side.denominator === 1 ? 'rule opportunity' : 'rule opportunities'}</div>
      <details><summary>Rule coverage</summary>
        <ul>{side.rules.map(rule => <li key={rule.id}>{rule.description} ({formatMagnitude(rule.numerator)} of {formatMagnitude(rule.denominator)})</li>)}</ul>
      </details>
    </>
  }
  return <>
    <Table className="history-metric-table" caption="Dataset comparison"><thead><tr><th scope="col">Metric</th><th scope="col">{before.version.number}</th><th scope="col">{after.version.number}</th></tr></thead>
      <tbody>{rows.map(([label, left, right]) => <tr key={label}><th scope="row">{label}</th><td>{formatMagnitude(left)}</td><td>{formatMagnitude(right)}</td></tr>)}</tbody>
    </Table>
    <h3>Structural and stored-value changes</h3>
    <ChangeList changes={changes} />
    {result.examples.length > 0 && <Table caption="Before and after evidence">
      <thead><tr><th scope="col">Change</th><th scope="col">Before</th><th scope="col">After</th></tr></thead>
      <tbody>{result.examples.map((example, index) => <tr key={index}>
        <th scope="row">{evidenceLabels[example.kind]}{example.column_name && <> · {example.column_name}</>}
          {(example.row_id || example.column_id) && <details className="review-precision"><summary>Technical references</summary>
            {example.row_id && <div>Row <code>{example.row_id}</code></div>}
            {example.column_id && <div>Column <code>{example.column_id}</code></div>}
          </details>}</th>
        <td>{example.before_position && <div>Row {example.before_position}</div>}{example.before ? <StoredValue value={example.before} /> : '—'}</td>
        <td>{example.after_position && <div>Row {example.after_position}</div>}{example.after ? <StoredValue value={example.after} /> : '—'}</td>
      </tr>)}</tbody>
    </Table>}
    <h3>Data quality</h3>
    {result.coverage_changed && <p className="review-notice" data-tone="warning">
      Applicable checks or their coverage differ between these versions. Interpret any score difference with that change in mind.
    </p>}
    <p className="history-score-difference">Score difference {result.score_difference === null ? 'unavailable' : `${result.score_difference > 0 ? '+' : ''}${formatMagnitude(result.score_difference)} percentage points`}.</p>
    <Table className="history-quality-table" caption="Structural quality scores and coverage"><thead><tr><th scope="col">Dimension</th><th scope="col">{before.version.number}</th><th scope="col">{after.version.number}</th></tr></thead>
      <tbody><tr><th scope="row">Structural quality</th><td>{score(before.score)}</td><td>{score(after.score)}</td></tr>
        {before.dimensions.map(item => <tr key={item.key}><th scope="row" className="history-dimension">{item.key}</th>
          <td>{dimension(item)}</td><td>{dimension(after.dimensions.find(other => other.key === item.key))}</td></tr>)}</tbody>
    </Table>
  </>
}

function CompareVersions({ id, before, after, refresh }: { id: string; before: string; after: string; refresh: () => void }) {
  const load = useCallback((signal: AbortSignal) => getComparison(id, before, after, signal), [id, before, after])
  const result = useResource(load, refresh)
  return <ReadState {...result} label="Comparing versions…">{result.data && <ComparisonTables result={result.data} />}</ReadState>
}

export function HistoryWorkspace({ dataset, refresh, gate, onCommit }: Actions) {
  const [tab, setTab] = useState('versions')
  const [selected, setSelected] = useState('')
  const [inspected, setInspected] = useState('')
  const [left, setLeft] = useState('')
  const [right, setRight] = useState('')
  const [restoredId, setRestoredId] = useState('')
  const { id, active_version: active, original_version: original, history_revision: revision } = dataset
  const load = useCallback(async (signal: AbortSignal) => {
    const result = await getHistory(id, signal)
    if (result.dataset.active_version.id !== active.id || result.dataset.history_revision !== revision) {
      throw new ImportRequestError('History has changed. Reloading the workspace.', 409)
    }
    const records = new Map<string, VersionRecord>()
    const newest = [...result.versions].reverse()
    for (let offset = 0; offset < newest.length; offset += 4) {
      const batch = await Promise.all(newest.slice(offset, offset + 4).map(version => getVersion(id, version.id, signal)))
      for (const record of batch) records.set(record.version.id, record)
    }
    return { ...result, records }
  }, [id, active.id, revision])
  const history = useResource(load, refresh)
  const versions = history.data?.versions ?? []
  const current = versions.find(version => version.id === selected) ?? active
  const before = versions.some(version => version.id === left) ? left : original.id
  const after = versions.some(version => version.id === right) ? right : active.id
  const inspection = versions.find(version => version.id === inspected)
  const selectedRecord = history.data?.records.get(current.id)
  const cursor = versions.findIndex(version => version.id === active.id)

  return <ReadState {...history} label="Loading version history…">
    <Tabs value={tab} onValueChange={setTab}>
      <TabList aria-label="History views"><Tab value="versions">Version history</Tab><Tab value="compare">Compare versions</Tab></TabList>
      {restoredId === active.id && <p role="status">Original restored. {active.number} is active.</p>}
      <TabPanel value="versions" className="history-panel">
        <div className="history-layout">
          <ol className="history-versions" aria-label="Retained versions">
            {[...versions].reverse().map((version, index) => {
              const record = history.data?.records.get(version.id)
              const name = record?.transformation?.name ??
                (version.id === original.id ? 'Import dataset' : parameterLabel(record?.operation ?? 'Operation'))
              const states = [
                version.id === active.id && 'Active',
                version.id === original.id && 'Original',
                versions.length - index - 1 > cursor && 'Redoable',
              ].filter(Boolean).join(' \u00b7 ')
              return <li key={version.id}>
                <Button variant="outline" aria-pressed={current.id === version.id} onClick={() => setSelected(version.id)}>
                  <strong>{version.number}</strong>{' '}
                  <span className="history-version-state">{states}</span>{' '}
                  <span className="history-operation-name">{name}</span>{' '}
                  <time dateTime={version.created_at}>{new Date(version.created_at).toLocaleString()}</time>
                </Button>
              </li>
            })}
          </ol>
          <section className="transform-panel" aria-label="Selected version details">
            {selectedRecord && <RecordDetails record={selectedRecord} versions={versions} />}
            <div className="history-actions">
              <Button variant="outline" onClick={() => setInspected(current.id)}>Inspect snapshot</Button>
              <Button variant="outline" onClick={() => { setLeft(original.id); setRight(current.id); setTab('compare') }}>Compare with original</Button>
            </div>
          </section>
        </div>
        {inspection && <HistoricalRows key={inspection.id} id={id} version={inspection} refresh={refresh} />}
        <RestoreControl key={`${active.id}/${revision}`} dataset={dataset} refresh={refresh} gate={gate} onCommit={(updated, base) => {
          setRestoredId(updated.active_version.id)
          onCommit(updated, base)
        }} />
      </TabPanel>
      <TabPanel value="compare" className="history-panel">
        <div className="history-selectors">
          <Select label="Before version" value={before} onChange={event => setLeft(event.target.value)}>
            {versions.map(version => <option key={version.id} value={version.id}>{version.number}{version.id === original.id ? ' · Original' : ''}</option>)}
          </Select>
          <Select label="After version" value={after} onChange={event => setRight(event.target.value)}>
            {versions.map(version => <option key={version.id} value={version.id}>{version.number}{version.id === active.id ? ' · Active' : ''}</option>)}
          </Select>
        </div>
        <CompareVersions id={id} before={before} after={after} refresh={refresh} />
      </TabPanel>
    </Tabs>
  </ReadState>
}
