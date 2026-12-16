import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { PreparationFields } from './PreparationFields'
import { CleanConfiguration, cleanConfigurationError, defaultMissingPolicy } from './CleanConfiguration'
import { StructureConfiguration, structuralDefaults, structuralError } from './StructureConfiguration'
import type { Dataset } from './api/imports'
import { ImportRequestError } from './api/imports'
import { applyPreview, createPreview, discardPreview, getOperations, getPreview } from './api/transformations'
import type { Operations, Parameters, Preview, Target } from './api/transformations'
import { useResource } from './exploration/resources'
import { TransformationReview } from './TransformationReview'
import { Button, Input, Select, Tab, TabList, TabPanel, Tabs } from './ui/controls'
import { ErrorState, LoadingState, StatusIndicator } from './ui/presentation'

type Commit = (dataset: Dataset, base: string) => void
export type MutationGate = { busy: boolean; begin: () => (() => void) | undefined }
type Busy = 'preview' | 'apply' | 'discard'

const lostPreview = new Set(['PREVIEW_EXPIRED', 'PREVIEW_DISCARDED', 'PREVIEW_CONSUMED',
  'PREVIEW_REPLACED', 'CANDIDATE_INVALID', 'PREVIEW_NOT_FOUND'])



function Editor({ target, options, initial, onCommit, onStale, onInteract, refresh, clean, suggested, gate }: {
  target: Target; options: Operations; initial: Preview | null; onCommit: Commit
  gate?: MutationGate
  clean: boolean; suggested?: { operation: string; params: Parameters }
  onStale: (message: string, base: string) => void; onInteract: () => void; refresh: () => void
}) {
  const group = (item: Operations['operations'][number]) => clean ? item.category : item.group ?? 'Columns'
  const categorized = clean || options.operations.some(item => item.group)
  const recover = initial && options.operations.some(item => item.id === initial.operation.id) ? initial : null
  const firstOperation = suggested?.operation ?? recover?.operation.id ?? (clean ? '' : options.operations[0]?.id ?? '')
  const [operation, setOperation] = useState(firstOperation)
  const [category, setCategory] = useState(() => {
    const initialOperation = options.operations.find(item => item.id === firstOperation) ?? options.operations[0]
    return initialOperation ? group(initialOperation) : ''
  })
  const [params, setParams] = useState<Parameters>(suggested?.params ?? recover?.parameters ?? structuralDefaults(firstOperation, options.columns))
  const [reviewedKey, setReviewedKey] = useState(recover ? JSON.stringify(recover.parameters) : '')
  const [column, setColumn] = useState(String(initial?.parameters.column_id ?? ''))
  const [name, setName] = useState(String(initial?.parameters.new_name ?? ''))
  const [preview, setPreview] = useState(initial)
  const [busy, setBusy] = useState<Busy>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [expiredId, setExpiredId] = useState(() =>
    initial && Date.parse(initial.expires_at) <= Date.now() ? initial.preview_id : undefined)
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
  const rename = operation === 'rename_column'
  const matches = preview?.operation.id === operation && (rename
    ? preview.parameters.column_id === column && preview.parameters.new_name === name
    : reviewedKey === JSON.stringify(params))
  const expired = !!preview && expiredId === preview.preview_id

  function clearFeedback() {
    onInteract()
    setError('')
    setNotice('')
  }

  async function run(action: Busy, task: () => Promise<void>) {
    if (inFlight.current) return
    const release = gate?.begin()
    if (gate && !release) return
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
      release?.()
      inFlight.current = false
      if (mounted.current) setBusy(undefined)
    }
  }

  const advanced = operation === 'derive_column' || operation === 'group_impute'
  const validation = !selected ? 'Choose an operation.'
    : rename && (!column || !name.trim() || Array.from(name).length > 128)
      ? 'Select a column and enter a name of 1 to 128 printable characters.'
      : advanced ? (!params.column_id || !params.method ? 'Choose a column and method.' : undefined)
      : clean ? cleanConfigurationError(operation, params, options.columns)
        : rename ? undefined : structuralError(operation, params, options.columns)

  function generate(event: FormEvent) {
    event.preventDefault()
    if (validation) return
    void run('preview', async () => {
      const result = await createPreview(target, operation, rename ? { column_id: column, new_name: name } : params)
      if (mounted.current) {
        setPreview(result)
        setReviewedKey(JSON.stringify(params))
      }
    })
  }

  const disabled = !!busy || !!gate?.busy
  const configuration = <section className="transform-panel" aria-labelledby="transform-config">
      <h2 id="transform-config">Configure operation</h2>
      <form noValidate onSubmit={generate} className="transform-form">

        <Select label="Operation" value={operation} disabled={disabled}
          onChange={event => { setOperation(event.target.value); setParams(['derive_column', 'group_impute'].includes(event.target.value) ? {} : structuralDefaults(event.target.value, options.columns)); clearFeedback() }}>
          {categorized && <option value="">Choose an operation</option>}
          {options.operations.filter(item => !categorized || group(item) === category).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </Select>
        {selected && <p>{selected.description}</p>}
        {advanced && <PreparationFields key={operation} group={operation === 'group_impute'} columns={options.columns}
          params={params} change={next => { setParams(next); clearFeedback() }} disabled={disabled} />}
        {!advanced && clean && selected && <CleanConfiguration key={operation} operation={operation} columns={options.columns}
          params={params} change={next => { setParams(next); clearFeedback() }} dataset={target} refresh={refresh} disabled={disabled} />}
        {!advanced && !clean && selected && !rename && <StructureConfiguration key={operation} operation={operation} columns={options.columns}
          params={params} change={next => { setParams(next); clearFeedback() }} limits={options.limits} disabled={disabled} />}
        {rename && selected && <>
          <Select label="Target column" required value={column} disabled={disabled}
            onChange={event => { setColumn(event.target.value); clearFeedback() }}>
            <option value="">Choose a column</option>
            {options.columns.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </Select>
          <Input label="New column name" required value={name} disabled={disabled} aria-describedby="rename-note"
            onChange={event => { setName(event.target.value); clearFeedback() }} />
          <p id="rename-note">{selected.preconditions.join(' ')}</p>
        </>}
        <Button type="submit" disabled={disabled || !!validation} aria-describedby={validation ? "preview-requirement" : undefined}>Generate preview</Button>
        {validation && <p id="preview-requirement" className="clean-help">{validation}</p>}
      </form>
    </section>
  const layout = <div className="transform-layout">
    {categorized && category ? <TabPanel asChild value={category}>{configuration}</TabPanel> : configuration}
    <section className="transform-panel" aria-labelledby="transform-review">
      <h2 id="transform-review">Review changes</h2>
      {busy && <div role="status"><LoadingState>{busy === 'preview' ? 'Generating preview…' : busy === 'apply' ? 'Applying operation…' : 'Discarding preview…'}</LoadingState></div>}
      {error && <ErrorState>{error}</ErrorState>}
      {notice && <p role="status">{notice}</p>}
      {preview ? <TransformationReview preview={preview} busy={disabled} matches={matches} expired={expired} columns={options.columns}
        apply={approveRedoDiscard => {
          if (!matches || expired || !preview.has_changes) return
          void run('apply', async () => {
            const result = await applyPreview(target, preview.preview_id, approveRedoDiscard)
            onCommit(result.dataset, target.version_id)
          })
        }}
        discard={() => void run('discard', async () => {
          await discardPreview(target, preview.preview_id)
          if (mounted.current) {
            setPreview(null)
            setNotice('Preview discarded. The active version is unchanged.')
          }
        })} /> : !busy && <p>Configure an operation and generate a preview. You’ll see what would change, examples, and any risks before applying.</p>}
    </section>
  </div>
  return categorized && category ? <Tabs value={category} onValueChange={value => {
    setCategory(value)
    setOperation('')
    setParams({})
    clearFeedback()
  }}>
    <TabList className="clean-tabs" aria-label={clean ? 'Cleaning categories' : 'Transformation categories'}>
      {[...new Set(options.operations.map(group))].map(group =>
        <Tab key={group} value={group} disabled={disabled}>{group}</Tab>)}
    </TabList>
    {layout}
  </Tabs> : layout
}

export function Transform({ dataset, refresh, onCommit, clean = false, gate }: {
  dataset: Dataset; refresh: () => void; onCommit: Commit; clean?: boolean; gate?: MutationGate
}) {
  const [search] = useSearchParams()
  const datasetId = dataset.id
  const versionId = dataset.active_version.id
  const historyRevision = dataset.history_revision
  const [applied, setApplied] = useState<string>()
  const [stale, setStale] = useState<{ message: string; base: string }>()
  const load = useCallback(async (signal: AbortSignal) => {
    const target = { dataset_id: datasetId, version_id: versionId }
    const options = await getOperations(target, signal)
    const initial = await getPreview(target, signal)
    return { options, initial }
  }, [datasetId, versionId])
  const result = useResource(load, refresh)
  const options = result.data && { ...result.data.options, operations: result.data.options.operations.filter(item => clean ? item.category !== 'transform' : item.category === 'transform') }
  const suggestedOperation = search.get('version') === versionId ? search.get('operation') : null
  const suggested = options?.operations.some(item => item.id === suggestedOperation) && suggestedOperation ? {
    operation: suggestedOperation,
    params: { ...(suggestedOperation === 'set_missing_policy' ? {
      policy: options.columns.find(column => column.id === search.get('column'))?.missing_policy ?? defaultMissingPolicy,
    } : {}), column_id: options.columns.some(column => column.id === search.get('column')) ? search.get('column') : undefined,
      method: suggestedOperation === 'treat_outliers' && ['iqr', 'zscore'].includes(search.get('method') ?? '') ? search.get('method') : undefined },
  } : undefined
  return <section className="transform-workspace" aria-label={clean ? 'Dataset cleaning' : 'Dataset transformation'}>
    <p>{dataset.filename} · {dataset.active_version.number} active · {dataset.original_version.number} original preserved</p>
    {applied === versionId && <div role="status"><StatusIndicator tone="success">
      Operation applied. {dataset.active_version.number} is active.
    </StatusIndicator></div>}
    {stale && stale.base !== versionId && <ErrorState>{stale.message} Review a preview for the current version.</ErrorState>}
    {result.loading && <div role="status"><LoadingState>Loading operations…</LoadingState></div>}
    {result.error && <div className="profile-feedback">
      <ErrorState>{result.error.message}</ErrorState><Button variant="outline" onClick={result.retry}>Retry operations</Button>
    </div>}
    {result.data && options && <Editor gate={gate} key={`${versionId}/${historyRevision}/${suggested?.operation ?? ''}/${search.get('column') ?? ''}`} target={{ dataset_id: datasetId, version_id: versionId }}
      options={options} initial={result.data.initial} refresh={refresh} clean={clean} suggested={suggested}
      onInteract={() => { setApplied(undefined); setStale(undefined) }}
      onStale={(message, base) => setStale({ message, base })} onCommit={(updated, base) => {
        setStale(undefined)
        setApplied(updated.active_version.id)
        onCommit(updated, base)
      }} />}
  </section>
}
