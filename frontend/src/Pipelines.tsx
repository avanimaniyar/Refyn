import { save } from './api/download'
import { useCallback, useState } from 'react'
import { ImportRequestError, request } from './api/imports'
import type { Dataset } from './api/imports'
import { applyPreview, createPreview, discardPreview, getOperations, getPreview } from './api/transformations'
import type { Operations, Parameters, Preview, Target } from './api/transformations'
import { useResource } from './exploration/resources'
import type { MutationGate } from './Transform'
import { PreparationFields } from './PreparationFields'
import { TransformationReview } from './TransformationReview'
import { Button, Checkbox, Input, Select } from './ui/controls'

type Step = { operation: string; schema_version: number; enabled: boolean; fit: 'reuse' | 'refit'; parameters: Parameters; bound: boolean }
type Recipe = { schema_version: number; steps: Step[]; inputs: { name: string; logical_type: string; missing: number; role?: string }[]
  bindings: Record<string,string>; rules: Parameters[] }
type Project = { recipe: Recipe; evidence: Parameters[]; project_version: number }
type Bundle = { project: Project; unsupported: string[] }
type Report = { recipe: Recipe; errors: string[]; warnings: string[]; columns: number; rows_at_most: number
  lineage: { step: number; sources: string[]; outputs: string[] }[] }

function path(target: Target) { return 'transformations/workflow?' + new URLSearchParams(target) }
function assess(target: Target, parameters: unknown) {
  return request<Report>('transformations/compatibility', { method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Refyn-Import': '1' },
    body: JSON.stringify({ ...target, operation: 'pipeline', parameters }) })
}
function message(error: unknown) { return error instanceof Error ? error.message : 'Workflow unavailable.' }

export function WorkflowDownloads({ target, derived }: { target: Target; derived?: boolean }) {
  const [bundle, setBundle] = useState<Bundle>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function load(kind: 'script' | 'notebook' | 'project') {
    setBusy(true)
    setError('')
    try {
      if (kind === 'project') setBundle(await request<Bundle>(path(target)))
      else {
        const file = await request<{ content: string }>(path(target) + '&artifact=' + kind)
        save(kind === 'script' ? 'workflow.py' : 'workflow.ipynb', file.content)
      }
    } catch (e) { setError(message(e)) } finally { setBusy(false) }
  }
  return <section className="transform-panel">
    <h2>Portable workflows</h2>
    {derived && <p>Recipes start from the combined snapshot. Recreate the relation separately. Pandas and exact replay are unavailable.</p>}
    <p>Recipes contain steps, rules and input expectations. Projects add historical evidence. Neither includes source rows. Keep labels, fitted values and parameters private.</p>
    {!bundle && <Button disabled={busy} onClick={() => load('project')}>Check workflow exports</Button>}
    {bundle && <>
      <div className="pipeline-actions">
        <Button variant="outline" onClick={() => save('recipe.json', JSON.stringify(bundle.project.recipe))}>Download recipe</Button>
        <Button variant="outline" onClick={() => save('project.refyn.json', JSON.stringify(bundle.project))}>Download Refyn project</Button>
      </div>
      <h3>Readable Python</h3>
      <p>Run on the same input with Python 3.13+, pandas and openpyxl for Excel. Missing fields and nulls merge. Excel, dates, Unicode, mixed types and Decimal rounding may differ. Features reuse fitted values. CSV loses types. For original uploads, use exact replay where available.</p>
      {bundle.unsupported.length ? <ul>{bundle.unsupported.map(note => <li key={note}>{note}</li>)}</ul>
        : <p role="status">All enabled steps have a readable translation.</p>}
      <div className="pipeline-actions">
        <Button disabled={busy || !!bundle.unsupported.length} onClick={() => load('script')}>Download Pandas script</Button>
        <Button disabled={busy || !!bundle.unsupported.length} onClick={() => load('notebook')}>Download Jupyter notebook</Button>
      </div>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>
}

function JsonEditor({ label, value, change }: { label: string; value: unknown; change: (raw: unknown) => void }) {
  const [text, setText] = useState(JSON.stringify(value, null, 2))
  const [error, setError] = useState('')
  return <details><summary>{label}</summary>
    <p>{Array.isArray(value) ? 'Paste a JSON array of checks from Data Quality. Rules only evaluate the final result.' :
      'Edit the JSON object with double-quoted keys and column names.'} Save the draft before assessing compatibility.</p>
    <label>JSON draft<textarea spellCheck={false} rows={7} value={text} onChange={e => setText(e.target.value)} /></label>
    <Button variant="outline" onClick={() => {
      try { change(JSON.parse(text)); setError('') } catch { setError(Array.isArray(value)
        ? 'Use a JSON array in square brackets. Check quotes and trailing commas.'
        : 'Use a JSON object in braces. Check quotes and trailing commas.') }
    }}>Save draft changes</Button>
    {error && <p role="alert">{error}</p>}
  </details>
}

function choicesFor(recipe: Recipe, index: number) {
  const names = new Set(recipe.inputs.map(c => c.name))
  for (const s of recipe.steps.slice(0,index)) {
    if (!s.enabled) continue
    const p = s.parameters
    if (s.operation === 'rename_column') {
      names.delete(String(p.column_id))
      names.add(String(p.new_name))
    } else if (s.operation === 'derive_column' && p.name) {
      const labels = (p.fitted as {labels?: string[]} | null)?.labels
      const width = p.method === 'one_hot' ? labels?.length ?? 0 : p.method === 'split' ? Number(p.parts ?? 2) : 0
      if (width) {
        for (let k=1; k<=Math.min(16,width); k++) names.add(String(p.name)+'_'+k)
      } else names.add(String(p.name))
    } else if (s.operation === 'group_impute' && p.indicator) names.add(String(p.indicator))
    else if (Array.isArray(p.column_ids)) {
      if (s.operation === 'drop_columns') p.column_ids.forEach(v => names.delete(v))
      if (s.operation === 'select_columns') {
        const keep = new Set(p.column_ids)
        for (const name of names) if (!keep.has(name)) names.delete(name)
      }
    }
  }
  return [...names].map(name => ({ id: name, name, logical_type:'text' as const,storage_dtype:'object' }))
}

function StepLedger({ summary }: { summary: Parameters }) {
  const ledger = summary.Ledger as { step: number; operation: string; affected: number; outputs?: string[]; impact: Preview['impact'] }[]
  const checks = summary.Checks as { column: string; kind: string; violations: number; skipped: number }[]
  return <details><summary>Step ledger and rule results</summary>
    {ledger?.map(entry => <details key={entry.step}>
      <summary>{entry.step}. {entry.operation.replaceAll('_',' ')} &middot; {entry.affected} affected rows</summary>
      {!!entry.outputs?.length && <p>Outputs &middot; {entry.outputs.join(', ')}</p>}
      {entry.impact?.length ? entry.impact.map((metric,i) =>
        <p key={i}>{metric.metric} &middot; {metric.before ?? 'unavailable'} to {metric.after ?? 'unavailable'}</p>) : <p>Statistical evidence unavailable.</p>}
    </details>)}
    {checks?.map((check,i) => <p key={i}>{check.column} &middot; {check.kind} &middot; {check.violations} violations, {check.skipped} skipped</p>)}
  </details>
}

type Props = { target: Target; gate: MutationGate; onCommit: (d: Dataset, base: string) => void }

function Editor({ target, gate, onCommit, project, options, pending }: Props & {
  project: Project; options: Operations; pending: Preview | null
}) {
  const [recipe, setRecipe] = useState(pending?.operation.id === 'pipeline' ? pending.parameters as Recipe : project.recipe)
  const [report, setReport] = useState<Report>()
  const [preview, setPreview] = useState(pending?.operation.id === 'pipeline' ? pending : null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [operation, setOperation] = useState('rename_column')
  const [evidence, setEvidence] = useState(project.evidence)
  const names = project.recipe.inputs.map(c => c.name)
  const locked = busy || gate.busy
  function edit(next: Recipe) { setRecipe(next); setReport(undefined); setError('') }
  function update(i: number, change: Partial<Step>) {
    edit({ ...recipe, steps: recipe.steps.map((s,j) => i === j ? { ...s, ...change } : s) })
  }
  function move(i: number, j: number) {
    const steps = recipe.steps.slice()
    steps.splice(j, 0, ...steps.splice(i, 1))
    edit({ ...recipe, steps })
  }
  async function run(task: () => Promise<void>) {
    const release = gate.begin()
    if (!release) return
    setBusy(true)
    setError('')
    try { await task() } catch (e) { setError(message(e)) } finally { setBusy(false); release() }
  }
  async function importFile(file: File) {
    if (file.size > 512000) throw Error('Choose a recipe or project up to 512 KB.')
    const raw = JSON.parse(await file.text())
    const checked = await assess(target, raw)
    setRecipe(checked.recipe)
    setEvidence(raw.project_version === 1 ? raw.evidence : [])
    setReport(checked)
  }
  function append() {
    const op = options.operations.find(o => o.id === operation)!
    const key = recipe.inputs[0].name
    const defaults: Record<string, Parameters> = {
      rename_column: { column_id: key, new_name: 'renamed' },
      derive_column: { column_id: key, method: 'standard', name: 'scaled', allow_rounding: false },
      clean_text: { column_id: key, method: 'trim' },
      fill_missing: { column_id: key, method: 'median' },
      convert_placeholders: { column_id: key, match:'empty' },
      map_categories: { column_id: key, mappings:[] },
      set_missing_policy: { column_id: key, policy: { empty:true, whitespace:false, tokens:[] } },
      convert_type: { column_id: key, target:'text', failures:'reject' },
      parse_format_date: { column_id: key, method:'parse_date', format:'iso', failures:'reject' },
      find_replace: { column_id:key, method:'exact',source:{kind:'text',value:''},replacement:{kind:'text',value:''} },
      drop_columns: { column_ids:[key] },
      select_columns: { column_ids:[key] },
      reorder_columns: { column_ids:recipe.inputs.map(c => c.name) },
      filter_rows: { conditions:[{column_id:key,operator:'is_missing'}],combine:'and',action:'remove' },
      sort_rows: { keys:[{column_id:key,direction:'asc',missing:'last'}] },
      remove_missing_rows: { column_ids:[key],match:'any' },
      treat_outliers: { column_id:key,method:'iqr',treatment:'cap',scope:'all' },
      remove_duplicates: { scope: 'full', keep: 'first' },
      group_impute: { column_id: key, method: 'median', minimum: 2, groups: [recipe.inputs[1]?.name], fallback: 'leave', missing_keys: 'leave' },
    }
    edit({ ...recipe, steps: [...recipe.steps, { operation, enabled: true, schema_version: op.schema_version,
      fit: 'refit', bound: false, parameters: defaults[operation] ?? {} }] })
  }
  return <div className="pipeline transform-workspace">
    <p>Start with active history or load a file after importing its dataset. Every preview rebuilds from the original import. Applying creates one undoable version.</p>
    {pending && pending.operation.id !== 'pipeline' && <p role="status">A new preview will replace your pending {pending.operation.name} preview.</p>}
    <div className="export-layout">
      <section className="transform-panel">
        <h2>Ordered steps ({recipe.steps.length})</h2>
        <fieldset className="transform-form" disabled={locked || !!preview}>
          <label>Import recipe or project<input type="file" accept=".json" onChange={e => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void run(() => importFile(file))
          }} /></label>
          {recipe.steps.map((s,i) => <section key={i + s.operation} className="quality-section">
            <h3>{i+1}. {options.operations.find(o => o.id === s.operation)?.name ?? s.operation} · v{s.schema_version}</h3>
            {s.bound && <p>Dataset-bound selection. Replace or disable before reuse.</p>}
            <Checkbox label={'Enable step ' + (i+1)} checked={s.enabled} onChange={() => update(i,{ enabled: !s.enabled })} />
            <div className="pipeline-actions">
              <Button variant="outline" disabled={!i} onClick={() => move(i,i-1)}>Move up</Button>
              <Button variant="outline" disabled={i+1 === recipe.steps.length} onClick={() => move(i,i+1)}>Move down</Button>
              <Button variant="quiet" onClick={() => edit({ ...recipe, steps: recipe.steps.filter((_,j) => i !== j) })}>Remove</Button>
            </div>
            {(s.operation === 'derive_column' || s.operation === 'group_impute') &&
              ['groups','additional','order'].every(field => s.parameters[field] == null || Array.isArray(s.parameters[field])) ?
              <PreparationFields group={s.operation === 'group_impute'} columns={choicesFor(recipe,i)} params={s.parameters}
                change={parameters => update(i,{ parameters, fit:'refit' })} disabled={locked || !!preview} />
              : Object.entries(s.parameters).map(([key,value]) => typeof value === 'string' ?
              <Input key={key} label={key === 'column_id' ? 'Source column name' : key.replaceAll('_',' ')} value={value}
                onChange={e => update(i,{ parameters: { ...s.parameters, [key]: e.target.value } })} /> :
              typeof value === 'boolean' ? <Checkbox key={key} label={key.replaceAll('_',' ')} checked={value}
                onChange={() => update(i,{ parameters: { ...s.parameters, [key]: !value } })} /> : null)}
            {s.operation === 'derive_column' && <Select label="Fit strategy" value={s.fit} onChange={e => update(i,{ fit: e.target.value as Step['fit'] })}>
              <option value="refit">Refit on this input</option><option value="reuse">Reuse recorded fit</option>
            </Select>}
            <JsonEditor key={JSON.stringify(s.parameters)} label="All parameters and selectors" value={s.parameters}
              change={raw => {
                if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw Error()
                update(i,{ parameters: raw as Parameters, bound: false })
              }} />
          </section>)}
          <Select label="New step" value={operation} onChange={e => setOperation(e.target.value)}>
            {options.operations.map(op => <option value={op.id} key={op.id}>{op.name}</option>)}
          </Select>
          <Button variant="outline" disabled={recipe.steps.length>=24} onClick={append}>Add step</Button>
          <JsonEditor key={JSON.stringify(recipe.rules)} label={'Validation rules ('+recipe.rules.length+')'} value={recipe.rules}
            change={raw => { if (!Array.isArray(raw)) throw Error(); edit({ ...recipe, rules: raw }) }} />
        </fieldset>
      </section>
      <section className="transform-panel">
        <h2>Compatibility and review</h2>
        <fieldset disabled={locked || !!preview} className="transform-form">
          <details><summary>Input bindings ({recipe.inputs.length})</summary>
            {recipe.inputs.map(c => <Select key={c.name} label={c.name + ' · ' + c.logical_type} value={Object.hasOwn(recipe.bindings,c.name) ? recipe.bindings[c.name] : c.name}
              onChange={e => edit({ ...recipe, bindings: { ...recipe.bindings, [c.name]: e.target.value } })}>
              {!names.includes(c.name) && <option value={c.name}>Unresolved</option>}
              {names.map(n => <option key={n} value={n}>{n}</option>)}
            </Select>)}
          </details>
          {!recipe.steps.some(step => step.enabled) && <p>Add or enable a step to preview changes. You can check input compatibility first.</p>}
          <Button onClick={() => run(async () => setReport(await assess(target,recipe)))}>Assess compatibility</Button>
          {report && <>
            <p role="status">{report.errors.length ? 'Resolve conflicts' : 'Schema compatible'} · Up to {report.rows_at_most} {report.rows_at_most === 1 ? 'row' : 'rows'} · {report.columns} estimated columns</p>
            {[...report.errors,...report.warnings].map((v,i) => <p key={i} className="review-notice" data-tone="warning">
              <strong>{i < report.errors.length ? 'Blocked' : 'Review'}</strong> {v}</p>)}
            {report.lineage.map(row => <p key={row.step}>Step {row.step} · {row.sources.join(', ') || 'All rows'} → {row.outputs.join(', ') || 'Existing columns'}</p>)}
            <Button variant="outline" onClick={() => save('recipe.json',JSON.stringify(report.recipe))}>Download edited recipe</Button>
            <Button disabled={!!report.errors.length || !recipe.steps.some(s => s.enabled)}
              onClick={() => run(async () => setPreview(await createPreview(target,'pipeline',report.recipe)))}>Confirm and preview pipeline</Button>
          </>}
        </fieldset>
        {busy && <p role="status">Working…</p>}
        {error && <p role="alert">{error}</p>}
        {!!evidence.length && <details><summary>Recorded evidence before edits</summary><pre>{JSON.stringify(evidence,null,2)}</pre></details>}
        {preview && <>
          <StepLedger summary={preview.summary ?? {}} />
          <details><summary>Reviewed recipe and fitted parameters</summary><pre>{JSON.stringify(preview.parameters,null,2)}</pre></details>
          <TransformationReview preview={preview} busy={locked} matches expired={Date.parse(preview.expires_at)<=Date.now()} columns={options.columns}
            discard={() => run(async () => { await discardPreview(target,preview.preview_id); setPreview(null) })}
            apply={approve => run(async () => { const result = await applyPreview(target,preview.preview_id,approve); onCommit(result.dataset,target.version_id) })} />
        </>}
      </section>
    </div>
  </div>
}

export function Pipelines({ dataset, gate, onCommit, refresh }: Omit<Props,'target'> & { dataset: Dataset; refresh: () => void }) {
  const id = dataset.id
  const version = dataset.active_version.id
  const load = useCallback(async (signal: AbortSignal) => {
    const target = { dataset_id:id, version_id:version }
    const read = async (attempt = 0): Promise<Bundle> => {
      try { return await request<Bundle>(path(target), { signal }) }
      catch (failure) {
        if (!(failure instanceof ImportRequestError) || failure.code !== 'READ_BUSY' || attempt >= 4 || signal.aborted) throw failure
        await new Promise(resolve => window.setTimeout(resolve, 200 * 2 ** attempt))
        return read(attempt + 1)
      }
    }
    const bundle = await read()
    const options = await getOperations(target,signal)
    const pending = await getPreview(target,signal)
    return { project:bundle.project, target, options, pending }
  },[id,version])
  const result = useResource(load,refresh)
  if (result.error) return <p role="alert">{result.error.message} <Button onClick={result.retry}>Retry pipeline</Button></p>
  if (!result.data) return <p role="status">Reading history…</p>
  return <>
    {dataset.lineage && <p>Recipes start from this derived snapshot. Recreate the join or append separately before using a recipe.</p>}
    <Editor {...result.data} gate={gate} onCommit={onCommit} />
  </>
}
