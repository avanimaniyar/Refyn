import { ChevronDown } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { json, request } from './api/imports'
import type { Dataset } from './api/imports'
import type { MutationGate } from './Transform'
import { Button, Checkbox, Dialog, Input, Select } from './ui/controls'

type Entry = { id: string; name: string; columns: string[]; rows: number; version: string }
type Stats = { unique: boolean; duplicates: number; missing: number; matched: number; unmatched: number }
type Report = { rows: number; columns: number; bytes: number; compatibility: string[]; issues: string[]
  cardinality?: string; expansion?: boolean; left?: Stats; right?: Stats }
type Props = { dataset: Dataset; gate: MutationGate; reload: () => void }

export function DatasetManager(props: Props) {
  const [open, setOpen] = useState(false)
  return <Dialog wide open={open} onOpenChange={value => { if (!props.gate.busy) setOpen(value) }}
    trigger={<Button variant="quiet" disabled={props.gate.busy}>Datasets <ChevronDown size={14} aria-hidden="true" /></Button>}
    title="Manage datasets" description="Each dataset keeps its own history. Switching clears pending previews and unsaved edits.">
    {open && <Catalog {...props} />}
  </Dialog>
}

function Catalog(props: Props) {
  const [items, setItems] = useState<Entry[]>()
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    void request<Entry[]>('catalog', { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setItems(data)
    }).catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => controller.abort()
  }, [])
  if (error) return <p role="alert">{error}</p>
  if (!items) return <p role="status">Loading datasets…</p>
  const left = items.find(d => d.id === props.dataset.id && d.version === props.dataset.active_version.id)
  if (!left) return <Button onClick={props.reload}>Reload changed workspace</Button>
  return <Manager {...props} left={left} items={items} />
}

function Manager({ dataset, gate, reload, left, items }: Props & { left: Entry; items: Entry[] }) {
  const others = items.filter(d => d.id !== left.id)
  const [name, setName] = useState(left.name)
  const [confirm, setConfirm] = useState(false)
  const [source, setSource] = useState(others[0]?.id)
  const right = others.find(d => d.id === source)
  const [kind, setKind] = useState('inner')
  const [pairs, setPairs] = useState([[0,0]])
  const [result, setResult] = useState('Combined data')
  const [report, setReport] = useState<Report>()
  const [error, setError] = useState('')
  const base = { left: left.id, left_version: left.version }
  const options = (entries: Entry[]) => entries.map(d =>
    <option key={d.id} value={d.id}>{d.name} · {d.rows} {d.rows === 1 ? 'row' : 'rows'} · {d.id.slice(0,6)}</option>)
  async function run(path: string, body: object, preview = false) {
    const finish = gate.begin()
    if (!finish) return
    setError('')
    try {
      const response = await request<Report>(path, json('POST', { ...base, ...body }))
      if (preview) setReport(response)
      else reload()
    } catch (e) { setError(e instanceof Error ? e.message : 'Please reload the workspace.') }
    finally { finish() }
  }
  function reset(mode: string, other: Entry) {
    setReport(undefined)
    setSource(other.id)
    setKind(mode)
    setPairs(mode === 'append' ? left.columns.map((c,i) => [i, other.columns.indexOf(c)]) : [[0,0]])
  }
  function combine(apply: boolean) {
    void run('relations', { right: source, right_version: right?.version, pairs, kind, name: result, apply }, !apply)
  }
  return <fieldset disabled={gate.busy} className="dataset-manager">
    <Select label="Active dataset" value={left.id} onChange={e => void run('catalog',{ action:'switch', target:e.target.value })}>{options(items)}</Select>
    <div className="pipeline-actions">
      <Input label="Display name" value={name} maxLength={80} onChange={e => setName(e.target.value)} />
      <Button variant="outline" disabled={!name.trim() || name === left.name} onClick={() => void run('catalog',{ action:'rename', target:left.id, name })}>Rename</Button>
      {!gate.busy && <Link className="button button--outline" to="/">Add or replace dataset</Link>}
    </div>
    {dataset.lineage && <details><summary>Source versions and mapping</summary><pre>{JSON.stringify(dataset.lineage,null,2)}</pre></details>}
    <Checkbox label={'Delete ' + left.name + ' and all its versions'} checked={confirm} onChange={e => setConfirm(e.target.checked)} />
    {confirm && <Button variant="outline" onClick={() => void run('catalog',{ action:'remove', target:left.id, confirm })}>Confirm deletion</Button>}
    {right && <details className="dataset-combine">
      <summary>Combine datasets</summary>
      <div className="dataset-manager">
      <div className="mapping-row">
        <Select label="Operation" value={kind} onChange={e => reset(e.target.value,right)}>
          {['inner','left','right','full','append'].map(k => <option key={k} value={k}>{k === 'append' ? 'Vertical append' : (k === 'full' ? 'Full outer' : k) + ' join'}</option>)}
        </Select>
        <Select label="Second dataset" value={source} onChange={e => reset(kind,others[e.target.selectedIndex])}>{options(others)}</Select>
      </div>
      <p>{kind === 'append' ? 'Map every column once. Types and missing policies must agree.' : 'Match all key pairs by exact stored type and value. Missing keys never match. Both sets of columns are retained.'}</p>
      {pairs.map((pair,i) => <div className="mapping-row" key={i}>
        {[left,right].map((d,j) => <Select key={d.id} label={(j ? 'Right' : 'Left') + ' column ' + (i+1)} value={pair[j]} disabled={!j && kind === 'append'}
          onChange={e => { setReport(undefined); setPairs(pairs.map((p,n) => n === i ? p.map((v,m) => m === j ? Number(e.target.value) : v) : p)) }}>
          <option value={-1} disabled>Choose column</option>
          {d.columns.map((c,index) => <option key={index} value={index}>{c}</option>)}
        </Select>)}
        {kind !== 'append' && pairs.length > 1 && <Button variant="quiet" onClick={() => { setReport(undefined); setPairs(pairs.filter((_,n) => i !== n)) }}>Remove pair {i+1}</Button>}
      </div>)}
      {kind !== 'append' && pairs.length < Math.min(left.columns.length,right.columns.length) &&
        <Button variant="outline" onClick={() => { setReport(undefined); setPairs([...pairs,[-1,-1]]) }}>Add key pair</Button>}
      <Input label="Result name" value={result} maxLength={80} onChange={e => { setResult(e.target.value); setReport(undefined) }} />
      <Button disabled={!result.trim() || pairs.flat().includes(-1)} onClick={() => combine(false)}>Review result</Button>
      {report && <section aria-live="polite">
        <h3>{report.rows} {report.rows === 1 ? 'row' : 'rows'} × {report.columns} {report.columns === 1 ? 'column' : 'columns'} · {report.bytes.toLocaleString()} bytes</h3>
        <p>{report.compatibility.join(' · ')}</p>
        <strong>{report.cardinality}</strong>
        {(['left','right'] as const).map(side => {
          const s = report[side]
          return s && <p key={side}>{side} · {s.unique ? 'unique' : s.duplicates + ' duplicate rows'} · {s.missing} missing · {s.matched} matched · {s.unmatched} unmatched</p>
        })}
        {report.expansion && <p role="alert">Many-to-many expansion. Each matching group produces every pair of rows.</p>}
        {report.issues.map(issue => <p role="alert" key={issue}>{issue}</p>)}
        <Button disabled={!!report.issues.length} onClick={() => combine(true)}>Create dataset</Button>
      </section>}
      </div>
    </details>}
    {error && <p role="alert">{error}</p>}
  </fieldset>
}
