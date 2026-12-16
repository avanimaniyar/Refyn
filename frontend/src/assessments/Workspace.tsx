import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { save } from '../api/download'
import { json, request } from '../api/imports'
import type { Dataset } from '../api/imports'
import { Button, Checkbox, Select } from '../ui/controls'
import { ComparisonReport, ReadinessReport } from './Reports'
import type { Comparison, Readiness } from './Reports'
import './assessments.css'

type Column = { name: string; type: string; role: string }
type Version = { id: string; number: string; rows: number; columns: Column[] }
type Entry = { id: string; name: string; current: string; versions: Version[] }
type Catalog = { stamp: string; active: string; datasets: Entry[] }
type Props = { ml: boolean; dataset: Dataset; refresh: () => void }

export default function AssessmentWorkspace({ ml, dataset, refresh }: Props) {
  const [data,setData] = useState<Catalog>()
  const [error,setError] = useState('')
  const [attempt,setAttempt] = useState(0)
  const id = dataset.id
  const version = dataset.active_version.id
  const stale = useCallback(() => {
    setData(undefined)
    setError('The workspace changed. Reload the dataset list.')
    refresh()
  },[refresh])
  useEffect(() => {
    const controller = new AbortController()
    void request<Catalog>('assessments/catalog',{signal:controller.signal}).then(c => {
      if (controller.signal.aborted) return
      if (c.active !== id || c.datasets.find(d => d.id === id)?.current !== version) { stale(); return }
      setData(c)
    }).catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => controller.abort()
  },[id,version,attempt,stale])
  const verify = useCallback(async () => {
    const response = await request<{stamp:string}>('assessments/catalog?stamp_only=true')
    return response.stamp === data?.stamp
  },[data])
  useEffect(() => {
    if (!data) return
    let live = true
    const check = () => { void verify().then(ok => { if (live && !ok) stale() }).catch(() => undefined) }
    const timer = window.setInterval(check,30000)
    window.addEventListener('focus',check)
    return () => { live = false; clearInterval(timer); window.removeEventListener('focus',check) }
  },[data,verify,stale])
  if (error) return <p role="alert">{error} <Button onClick={() => {setError(''); setAttempt(v => v+1)}}>Reload datasets</Button></p>
  if (!data) return <p role="status">Reading available versions…</p>
  if (!ml && data.datasets.length<2) return <section className="study-card"><h2>Choose a second dataset</h2>
    <p>Import another file and select Add as another dataset to keep the current one.</p>
    <Link className="button button--outline" to="/">Import dataset</Link></section>
  return <Studio catalog={data} ml={ml} verify={verify} stale={stale}/>
}

type Output = { configuration: object; report: Readiness | Comparison }
const identity = (entry: Entry, version: Version) => ({dataset:entry.id,version:version.id})
const current = (entry: Entry) => entry.versions.find(v => v.id === entry.current)!
const match = (a: Version,b: Version) => a.columns.map(c => b.columns.findIndex(d => c.name === d.name))

function Studio({catalog,ml,verify,stale}:{catalog:Catalog;ml:boolean;verify:()=>Promise<boolean>;stale:()=>void}) {
  const active = catalog.datasets.find(d => d.id === catalog.active)!
  const other = catalog.datasets.find(d => d.id !== active.id) ?? active
  const [left,setLeft] = useState(active)
  const [right,setRight] = useState(other)
  const [a,setA] = useState(current(left))
  const [b,setB] = useState(current(right))
  const [mapping,setMapping] = useState(() => match(a,b))
  const [keys,setKeys] = useState<number[]>([])
  const [task,setTask] = useState('classification')
  const [target,setTarget] = useState(-1)
  const [special,setSpecial] = useState([-1,-1,-1])
  const [features,setFeatures] = useState<number[]>([])
  const [busy,setBusy] = useState(false)
  const [result,setResult] = useState<Output>()
  const [error,setError] = useState('')
  const generation = useRef(0)
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => { generation.current++; controller.current?.abort() },[])
  const pairs = mapping.flatMap((j,i) => j<0 ? [] : [[i,j]])
  const duplicate = new Set(pairs.map(p => p[1])).size !== pairs.length
  function clear() { generation.current++; setResult(undefined); setError('') }
  function choose(index:number,d:Entry,v:Version) {
    if (index===0) { setLeft(d); setA(v); setMapping(match(v,b)) }
    else { setRight(d); setB(v); setMapping(match(a,v)) }
    setKeys([])
  }
  async function run() {
    clear()
    const seq = generation.current
    setBusy(true)
    controller.current = new AbortController()
    const nullable = special.map(v => v<0 ? null : v)
    const config = { stamp:catalog.stamp,left:identity(left,a), ...(ml ?
      {task,target,features,identifier:nullable[0],temporal:nullable[1],group:nullable[2]} :
      {right:identity(right,b),pairs,keys:pairs.flatMap(([i],k) => keys.includes(i) ? [k] : [])}) }
    try {
      const data = await request<Output>('assessments/'+(ml?'readiness':'compare'),{...json('POST',config),signal:controller.current.signal})
      if (seq!==generation.current) return
      if ((data.configuration as {stamp:string}).stamp!==catalog.stamp) { stale(); return }
      setResult(data)
    } catch(e) {
      if (seq===generation.current) {
        if ((e as {code?:string}).code==='STALE_VERSION') stale()
        else setError((e as Error).message)
      }
    } finally { if (seq===generation.current) setBusy(false) }
  }
  async function download() {
    const seq=generation.current
    if (!result) return
    try {
      const ok=await verify()
      if (seq!==generation.current) return
      if (!ok) { stale(); return }
      const source = (e:Entry,v:Version) => ({name:e.name,version:v.number,columns:v.columns})
      save(ml?'ml-readiness.json':'comparison.json',JSON.stringify({
        schema_version:1,...result,inputs:ml?[source(left,a)]:[source(left,a),source(right,b)],
        limitations:ml?'Descriptive screening only. Fit preprocessing on training data only. No guarantee of performance or leakage.':
          'Empirical KS, Wasserstein in input units and base-2 JS divergence. No significance or causal inference.',
      },null,2))
    } catch { if (seq===generation.current) setError('Could not verify versions for download.') }
  }
  const toggle = (values:number[],i:number) => values.includes(i) ? values.filter(v => v!==i) : [...values,i]
  const options = (cols:Column[],exclude=-1) => cols.map((c,i) => <option key={i} value={i} disabled={i===exclude}>{c.name} · {c.type}</option>)
  const valid = ml ? target>=0 && features.length>0 && features.length<=24 : left.id!==right.id && !duplicate && keys.length<=8
  return <div className="study">
    <fieldset disabled={busy} className="study-card" onChange={clear}>
      {ml ? <>
        <h2>{left.name} · {a.number} · {a.rows.toLocaleString()} {a.rows === 1 ? 'row' : 'rows'}</h2>
        <div className="study-fields">
          <Select label="Prediction task" value={task} onChange={e => setTask(e.target.value)}>
            <option value="classification">Classification</option><option value="regression">Regression</option>
          </Select>
          <Select label="Target" value={target} onChange={e => {
            const i=Number(e.target.value)
            setTarget(i);setFeatures(features.filter(f=>f!==i));setSpecial(special.map(f=>f===i?-1:f))
          }}><option value={-1}>Choose an outcome</option>{options(a.columns)}</Select>
          {['Identifier','Time column','Group column'].map((name,i) => <Select key={name} label={name} value={special[i]}
            onChange={e => setSpecial(special.map((v,k)=>k===i?Number(e.target.value):v))}>
            <option value={-1}>None</option>{options(a.columns,target)}</Select>)}
        </div>
        <h3>Features · {features.length} selected · {a.columns.length - Number(target >= 0)} available · maximum 24</h3>
        <div className="study-features">{a.columns.map((c,i) => <Checkbox key={i} label={c.name+' · '+c.type}
          checked={features.includes(i)} disabled={i===target || (features.length>=24 && !features.includes(i))}
          onChange={() => setFeatures(toggle(features,i))}/>)}</div>
        <p>Choose an outcome and at least one predictor. Role selections are optional. No model is trained and no data is changed.</p>
      </> : <>
        <div className="study-fields sources">{[left,right].map((d,i) => <div key={i}>
          <Select label={i?'Comparison dataset':'Baseline dataset'} value={d.id} onChange={e => {
            const next=catalog.datasets.find(x => x.id===e.target.value)!
            choose(i,next,current(next))
          }}>{catalog.datasets.map(x=><option key={x.id} value={x.id}>{x.name} · {x.id.slice(0,6)}</option>)}</Select>
          <Select label={i?'Comparison version':'Baseline version'} value={(i?b:a).id}
            onChange={e=>choose(i,d,d.versions.find(v=>v.id===e.target.value)!)}>
            {d.versions.map(v=><option key={v.id} value={v.id}>{v.number} · {v.rows.toLocaleString()} {v.rows === 1 ? 'row' : 'rows'}</option>)}
          </Select>
        </div>)}</div>
        <h2>Column mapping · {pairs.length} {pairs.length === 1 ? 'pair' : 'pairs'}</h2>
        <p>Review exact-name suggestions. Unmapped columns count as added or removed. Select up to eight key pairs for row alignment.</p>
        <div className="study-mapping">{a.columns.map((c,i) => <div key={i}>
          <Select label={c.name+' · '+c.type} value={mapping[i]} onChange={e=>{
            setMapping(mapping.map((v,k)=>k===i?Number(e.target.value):v));setKeys(keys.filter(k=>k!==i))
          }}><option value={-1}>Unmapped</option>{options(b.columns)}</Select>
          <Checkbox label="Key" aria-label={'Key '+c.name} disabled={mapping[i]<0 || (keys.length>=8 && !keys.includes(i))}
            checked={keys.includes(i)} onChange={()=>setKeys(toggle(keys,i))}/>
        </div>)}</div>
        {duplicate && <p role="alert">Map each comparison column only once.</p>}
        {left.id===right.id && <p role="alert">Select two different datasets.</p>}
      </>}
      <Button disabled={!valid} onClick={()=>void run()}>{ml?'Assess readiness':'Compare versions'}</Button>
    </fieldset>
    {busy && <p role="status">Calculating evidence…</p>}
    {error && <p role="alert">{error}</p>}
    {result && <>
      <div className="study-heading"><h2 role="status">{ml?'Readiness findings':'Comparison findings'}</h2>
        <Button variant="outline" onClick={()=>void download()}>Download JSON report</Button></div>
      {ml ? <ReadinessReport data={result.report as Readiness}/> : <ComparisonReport data={result.report as Comparison}/>}
    </>}
  </div>
}
