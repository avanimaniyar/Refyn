import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { Dataset } from './api/imports'
import { ImportRequestError } from './api/imports'
import { applyPreview, createPreview, discardPreview, getOperations, getPreview } from './api/transformations'
import type { ChangeSummary, Operations, Preview, Target } from './api/transformations'
import { useResource } from './exploration/resources'
import { ValueLabel } from './exploration/Inspector'
import { Button, Input, Select } from './ui/controls'
import { ErrorState, LoadingState, StatusIndicator, Table } from './ui/presentation'

type Commit = (dataset: Dataset, base: string) => void
type Busy = 'preview' | 'apply' | 'discard'

const lostPreview = new Set(['PREVIEW_EXPIRED', 'PREVIEW_DISCARDED', 'PREVIEW_CONSUMED',
  'PREVIEW_REPLACED', 'CANDIDATE_INVALID', 'PREVIEW_NOT_FOUND'])

const evidenceLabels: Record<string, string> = {
  cell: 'Stored value', row_added: 'Row added', row_removed: 'Row removed',
  column_added: 'Column added', column_removed: 'Column removed',
  column_renamed: 'Column name', type: 'Logical type',
  row_order: 'Row position', column_order: 'Column position',
}

function Summary({ changes }: { changes: ChangeSummary }) {
  const entries = [
    ['Rows', `${changes.before.rows} → ${changes.after.rows}`], ['Columns', `${changes.before.columns} → ${changes.after.columns}`],
    ['Renamed columns', changes.renamed_columns], ['Modified cells', changes.modified_cells],
    ['Affected rows', changes.affected_rows], ['Affected columns', changes.affected_columns],
    ['Added / removed rows', `${changes.added_rows} / ${changes.removed_rows}`],
    ['Added / removed columns', `${changes.added_columns} / ${changes.removed_columns}`],
    ['Logical type changes', changes.changed_types],
  ]
  return <dl className="transform-summary">
    {entries.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    <div><dt>Ordering</dt><dd>{changes.row_order_changed || changes.column_order_changed ? 'Changed' : 'Unchanged'}</dd></div>
  </dl>
}

function Review({ preview, busy, matches, expired, apply, discard }: {
  preview: Preview; busy?: Busy; matches: boolean; expired: boolean; apply: () => void; discard: () => void
}) {
  return <>
    <h3>{preview.operation.name}</h3>
    <p>Review changes from {preview.base_version.number}. The original dataset is preserved.</p>
    <p>Expires {new Date(preview.expires_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}.</p>
    {preview.operation.destructive && <p role="status">This operation removes data from the candidate version.</p>}
    {preview.warnings.length > 0 && <ul>{preview.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>}
    <Summary changes={preview.changes} />
    {preview.examples.length > 0 && <Table caption="Before and after">
      <thead><tr><th scope="col">Change</th><th scope="col">Current version</th><th scope="col">Candidate</th></tr></thead>
      <tbody>{preview.examples.map((example, index) => <tr key={index}>
        <th scope="row">{evidenceLabels[example.kind] ?? example.kind}</th>
        <td>{example.before ? <ValueLabel value={example.before} /> : '—'}</td>
        <td className="transform-candidate-value">{example.after ? <ValueLabel value={example.after} /> : '—'}</td>
      </tr>)}</tbody>
    </Table>}
    {!preview.has_changes && <p role="status">No changes to apply. Enter a different column name to continue.</p>}
    {!matches && <p role="status">The configuration changed. Generate a new preview before applying.</p>}
    {expired && <p role="status">This preview expired. Generate a fresh preview.</p>}
    <div className="transform-actions">
      <Button disabled={!!busy || !matches || expired || !preview.has_changes} onClick={apply}>Apply operation</Button>
      <Button variant="outline" disabled={!!busy || expired} onClick={discard}>Discard preview</Button>
    </div>
  </>
}

function Editor({ target, options, initial, onCommit, onStale, refresh }: {
  target: Target; options: Operations; initial: Preview | null; onCommit: Commit
  onStale: (message: string, base: string) => void; refresh: () => void
}) {
  const [operation, setOperation] = useState(initial?.operation.id ?? options.operations[0]?.id ?? '')
  const [column, setColumn] = useState(String(initial?.parameters.column_id ?? ''))
  const [name, setName] = useState(String(initial?.parameters.new_name ?? ''))
  const [preview, setPreview] = useState(initial)
  const [busy, setBusy] = useState<Busy>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [expiredId, setExpiredId] = useState<string>()
  const mounted = useRef(false)
  const inFlight = useRef(false)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    if (!preview) return
    const timer = window.setTimeout(() => setExpiredId(preview.preview_id),
      Math.max(0, Date.parse(preview.expires_at) - Date.now()))
    return () => window.clearTimeout(timer)
  }, [preview])

  const selected = options.operations.find(item => item.id === operation)
  const matches = preview?.operation.id === operation && preview.parameters.column_id === column
    && preview.parameters.new_name === name
  const expired = !!preview && expiredId === preview.preview_id

  function clearFeedback() {
    setError('')
    setNotice('')
  }

  async function run(action: Busy, task: () => Promise<void>) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(action)
    clearFeedback()
    try {
      await task()
    } catch (failure) {
      if (mounted.current && failure instanceof ImportRequestError && failure.code === 'STALE_VERSION') {
        onStale(failure.message, target.version_id)
      }
      if (failure instanceof ImportRequestError && (failure.status === 401
        || ['STALE_VERSION', 'PREVIEW_CONSUMED', 'DATASET_NOT_FOUND'].includes(failure.code ?? ''))) refresh()
      if (mounted.current) {
        setError(failure instanceof Error ? failure.message : 'The transformation could not be completed.')
        if (failure instanceof ImportRequestError && lostPreview.has(failure.code ?? '')) setPreview(null)
      }
    } finally {
      inFlight.current = false
      if (mounted.current) setBusy(undefined)
    }
  }

  function generate(event: FormEvent) {
    event.preventDefault()
    if (!selected || !column || !name.trim() || Array.from(name).length > 128) {
      setError('Select a column and enter a name of 1 to 128 printable characters.')
      return
    }
    void run('preview', async () => {
      const result = await createPreview(target, operation, { column_id: column, new_name: name })
      if (mounted.current) setPreview(result)
    })
  }

  return <div className="transform-layout">
    <section className="transform-panel" aria-labelledby="transform-config">
      <h2 id="transform-config">Configure operation</h2>
      <form noValidate onSubmit={generate} className="transform-form">
        <Select label="Operation" value={operation} disabled={!!busy}
          onChange={event => { setOperation(event.target.value); clearFeedback() }}>
          {options.operations.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </Select>
        {selected && <p>{selected.description}</p>}
        {selected?.id === 'rename_column' && <>
          <Select label="Target column" required value={column} disabled={!!busy}
            onChange={event => { setColumn(event.target.value); clearFeedback() }}>
            <option value="">Choose a column</option>
            {options.columns.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </Select>
          <Input label="New column name" required value={name} disabled={!!busy} aria-describedby="rename-note"
            onChange={event => { setName(event.target.value); clearFeedback() }} />
          <p id="rename-note">{selected.preconditions.join(' ')}</p>
        </>}
        <Button type="submit" disabled={!!busy || !selected}>Generate preview</Button>
      </form>
    </section>
    <section className="transform-panel" aria-labelledby="transform-review">
      <h2 id="transform-review">Review changes</h2>
      {busy && <div role="status"><LoadingState>{busy === 'preview' ? 'Generating preview…' : busy === 'apply' ? 'Applying operation…' : 'Discarding preview…'}</LoadingState></div>}
      {error && <ErrorState>{error}</ErrorState>}
      {notice && <p role="status">{notice}</p>}
      {preview ? <Review preview={preview} busy={busy} matches={matches} expired={expired}
        apply={() => {
          if (!matches || expired || !preview.has_changes) return
          void run('apply', async () => {
            const result = await applyPreview(target, preview.preview_id)
            onCommit(result.dataset, target.version_id)
          })
        }}
        discard={() => void run('discard', async () => {
          await discardPreview(target, preview.preview_id)
          if (mounted.current) {
            setPreview(null)
            setNotice('Preview discarded. The active version is unchanged.')
          }
        })} /> : !busy && <p>Generate a preview to see the candidate and review its changes.</p>}
    </section>
  </div>
}

export function Transform({ dataset, refresh, onCommit }: {
  dataset: Dataset; refresh: () => void; onCommit: Commit
}) {
  const datasetId = dataset.id
  const versionId = dataset.active_version.id
  const [applied, setApplied] = useState<string>()
  const [stale, setStale] = useState<{ message: string; base: string }>()
  const load = useCallback(async (signal: AbortSignal) => {
    const target = { dataset_id: datasetId, version_id: versionId }
    const options = await getOperations(target, signal)
    const initial = await getPreview(target, signal)
    return { options, initial }
  }, [datasetId, versionId])
  const result = useResource(load, refresh)
  return <section className="transform-workspace" aria-label="Dataset transformation">
    <p>{dataset.filename} · {dataset.active_version.number} active · {dataset.original_version.number} original preserved</p>
    {applied === versionId && <div role="status"><StatusIndicator tone="success">
      Operation applied. {dataset.active_version.number} is active.
    </StatusIndicator></div>}
    {stale && stale.base !== versionId && <ErrorState>{stale.message} Review a preview for the current version.</ErrorState>}
    {result.loading && <div role="status"><LoadingState>Loading operations…</LoadingState></div>}
    {result.error && <div className="profile-feedback">
      <ErrorState>{result.error.message}</ErrorState><Button variant="outline" onClick={result.retry}>Retry operations</Button>
    </div>}
    {result.data && <Editor key={versionId} target={{ dataset_id: datasetId, version_id: versionId }}
      options={result.data.options} initial={result.data.initial} refresh={refresh}
      onStale={(message, base) => setStale({ message, base })} onCommit={(updated, base) => {
        setStale(undefined)
        setApplied(updated.active_version.id)
        onCommit(updated, base)
      }} />}
  </section>
}
