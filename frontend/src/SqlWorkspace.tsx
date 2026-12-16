import { useCallback, useEffect, useRef, useState } from 'react'
import { Download, Play, Square } from 'lucide-react'
import { json, request } from './api/imports'
import type { Dataset } from './api/imports'
import { Button, Select } from './ui/controls'
import './sql.css'

type Column = { name: string; logical_type: string; sql_type: string; warnings: string[] }
type Table = { id: string; name: string; table: string; version: string; columns: Column[] }
type Schema = { active: string; versions: Record<string,string>; tables: Table[]; history: string[] }
type Result = Pick<Schema,'active'|'versions'|'history'> & {
  columns: string[]; rows: (string|null)[][]; truncated: boolean; elapsed_ms: number; csv: string
}

const ticket = () => crypto.randomUUID().replaceAll('-', '')
const quote = (s: string) => '"' + s.replaceAll('"','""') + '"'
const keywords = /('(?:''|[^'])*'|"(?:""|[^"])*"|--[^\n]*|\b(?:select|from|where|and|or|as|with|by|having|limit|order|group|asc|desc|case|when|then|else|end|distinct|join|inner|left|right|outer|full|on|over|partition|count|sum|avg|max|min|rank|row_number|null|is|not)\b)/gi

function examples(t: Table, tables: Table[]) {
  const k = quote(t.columns[0].name)
  const other = tables.find(o => o.id !== t.id && o.columns.some(c => c.name === t.columns[0].name && c.sql_type === t.columns[0].sql_type))
  return [
    ['Preview rows', 'SELECT *\nFROM ' + t.table + '\nLIMIT 50'],
    ['Count by first column', 'SELECT ' + k + ', COUNT(*) AS records\nFROM ' + t.table + '\nGROUP BY 1\nORDER BY records DESC\nLIMIT 20'],
    ['Rank rows', 'SELECT *, ROW_NUMBER() OVER (ORDER BY ' + k + ') AS position\nFROM ' + t.table + '\nLIMIT 50'],
    ...(other ? [['Join on ' + k, 'SELECT a.*, b.*\nFROM ' + t.table + ' AS a\nLEFT JOIN ' + other.table + ' AS b\n  ON a.' + k + ' = b.' + k + '\nLIMIT 50']] : []),
  ]
}

function cancelJob(id: string) {
  void request('sql/cancel',json('POST',{request_id:id})).catch(() => undefined)
}

export function SqlWorkspace({ dataset, refresh }: {dataset: Dataset; refresh: () => void}) {
  const [schema,setSchema] = useState<Schema>()
  const [result,setResult] = useState<Result>()
  const [error,setError] = useState('')
  const [sql,setSql] = useState('')
  const [running,setRunning] = useState(false)
  const [attempt,retry] = useState(0)
  const job = useRef('')
  const downloadAttempt = useRef(0)
  const editor = useRef<HTMLTextAreaElement>(null)
  const paint = useRef<HTMLPreElement>(null)
  const id = dataset.id
  const version = dataset.active_version.id
  const invalidate = useCallback(() => {
    downloadAttempt.current++
    if (job.current) cancelJob(job.current)
    job.current = ''
    setRunning(false)
    setSchema(undefined)
    setResult(undefined)
    setError('Dataset versions changed. Reload the schema before running again.')
    refresh()
  },[refresh])

  useEffect(() => {
    const timer = window.setTimeout(async () => {
      const key = ticket()
      job.current = key
      try {
        const data = await request<Schema>('sql/schema',json('POST',{request_id:key}))
        if (job.current !== key) return
        const active = data.tables.find(t => t.id === id)
        if (!active || data.active !== id || data.versions[id] !== version) { invalidate(); return }
        setSchema(data)
        setSql(old => old || examples(active,data.tables)[0][1])
      } catch (e) {
        if (job.current === key) setError((e as Error).message)
      } finally { if (job.current === key) job.current = '' }
    },0)
    return () => {
      clearTimeout(timer)
      downloadAttempt.current = 0
      if (job.current) cancelJob(job.current)
      job.current = ''
    }
  },[attempt,id,version,invalidate])

  const valid = useCallback(async () => {
    if (!schema) return false
    const [entries,session] = await Promise.all([
      request<{id:string;version:string}[]>('catalog'),
      request<{dataset: Dataset | null}>('sessions/current'),
    ])
    if (session.dataset?.id !== schema.active) return false
    return entries.length === Object.keys(schema.versions).length &&
      entries.every(d => schema.versions[d.id] === d.version)
  },[schema])
  useEffect(() => {
    let mounted = true
    const check = () => { if (schema) void valid().then(ok => {
      if (mounted && !ok) invalidate()
    }).catch(() => { if (mounted) invalidate() }) }
    const timer = window.setInterval(check,15000)
    window.addEventListener('focus',check)
    return () => { mounted = false; clearInterval(timer); window.removeEventListener('focus',check) }
  },[schema,valid,invalidate])

  function change(value: string) {
    downloadAttempt.current++
    setSql(value)
    setResult(undefined)
    setError('')
  }
  function insert(value: string) {
    const area = editor.current
    if (!area) return
    const position = area.selectionStart
    change(sql.slice(0,position) + value + sql.slice(area.selectionEnd))
    area.focus()
    requestAnimationFrame(() => area.setSelectionRange(position+value.length,position+value.length))
  }
  async function run() {
    if (!schema || job.current || !sql.trim()) return
    const key = ticket()
    job.current = key
    setError('')
    setResult(undefined)
    downloadAttempt.current++
    setRunning(true)
    try {
      const data = await request<Result>('sql/run',json('POST',{ request_id:key, sql, active:id, versions:schema.versions }))
      if (job.current !== key) return
      if (data.active !== id || JSON.stringify(data.versions) !== JSON.stringify(schema.versions)) { invalidate(); return }
      setResult(data)
      setSchema({...schema,history:data.history})
    } catch (e) {
      if (job.current === key) {
        if ((e as {code?:string}).code === 'SQL_STALE') invalidate()
        else setError((e as Error).message)
      }
    } finally {
      if (job.current === key) { job.current = ''; setRunning(false) }
    }
  }
  async function download() {
    if (!result) return
    const serial = ++downloadAttempt.current
    const current = await valid().catch(() => false)
    if (serial !== downloadAttempt.current) return
    if (!current) { invalidate(); return }
    const a = document.createElement('a')
    a.href = 'data:text/csv;base64,' + result.csv
    a.download = 'refyn-sql.csv'
    a.click()
  }

  if (!schema) return error ? <div role="alert">{error} <Button onClick={() => { setError(''); retry(n => n+1) }}>Reload schema</Button></div>
    : <p role="status">Reading local SQL schema…</p>
  const choices = examples(schema.tables.find(t => t.id === id)!,schema.tables)
  const notes = schema.tables.flatMap(t => t.columns.flatMap(c => c.warnings.map(w => t.name + ' / ' + c.name + ' — ' + w)))
  return <div className="sql-layout">
    <aside aria-label="Dataset schemas" className="sql-schema">
      <h2>Tables · {schema.tables.length}</h2>
      <p>Insert a table or column at the cursor.</p>
      {schema.tables.map(t => <details key={t.id} open={t.id === id}>
        <summary>{t.name} · {t.version}</summary>
        <button disabled={running} onClick={() => insert(t.table)}>{t.table}</button>
        {t.columns.map(c => <button key={c.name} disabled={running} onClick={() => insert(quote(c.name))}>
          {c.name}<small>{c.logical_type} → {c.sql_type}</small>
        </button>)}
      </details>)}
    </aside>
    <div className="sql-main">
      <div className="sql-tools">
        <Select label="Examples" disabled={running} value="" onChange={e => change(choices[Number(e.target.value)][1])}>
          <option value="" disabled>Load example</option>
          {choices.map(([name],i) => <option key={name} value={i}>{name}</option>)}
        </Select>
        <Select label="Session history" disabled={running || !schema.history.length} value="" onChange={e => change(schema.history[Number(e.target.value)])}>
          <option value="" disabled>{schema.history.length ? 'Load previous query' : 'No queries yet'}</option>
          {schema.history.map((q,i) => <option key={i} value={i}>{q}</option>)}
        </Select>
      </div>
      <div className="sql-editor">
        <pre aria-hidden="true" ref={paint}>{sql.split(keywords).map((word,i) => i%2 ? <b key={i}>{word}</b> : word)}{'\n'}</pre>
        <textarea ref={editor} disabled={running} aria-label="SQL query" spellCheck={false} value={sql} maxLength={8192}
          onChange={e => change(e.target.value)} onScroll={e => { if (paint.current) paint.current.scrollTop = e.currentTarget.scrollTop }}
          onKeyDown={e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); void run() } }} />
      </div>
      <div className="sql-actions">
        <Button disabled={running || !sql.trim()} onClick={() => void run()}><Play size={15}/>Run query</Button>
        <Button variant="outline" disabled={!running} onClick={() => {
          cancelJob(job.current); job.current = ''; setRunning(false); setError('Query cancelled.')
        }}><Square size={14}/>Cancel</Button>
        <small>Ctrl / ⌘ + Enter · Read only · 10 s limit</small>
      </div>
      <p>Nulls, absent fields and policy exclusions become SQL NULL. Results use DuckDB arithmetic and casts.</p>
      {!!notes.length && <details className="sql-notes"><summary>Conversion warnings ({notes.length})</summary>
        {notes.map((note,i) => <p key={i}>{note}</p>)}</details>}
      {error && <p role="alert">{error}</p>}
      {running && <p role="status">Running query…</p>}
      {result && <>
        <div className="sql-actions">
          <h2 role="status">{result.rows.length} {result.rows.length === 1 ? 'row' : 'rows'} · {result.elapsed_ms} ms</h2>
          <Button variant="outline" onClick={() => void download()}><Download size={16}/>Download CSV</Button>
        </div>
        {result.truncated && <p role="alert">Truncated at the 500-row or 512 KiB limit. CSV contains displayed rows only.</p>}
        <div className="sql-results" tabIndex={0} role="region" aria-label="Query results">
          <table><thead><tr>{result.columns.map((c,i) => <th scope="col" key={i}>{c}</th>)}</tr></thead>
            <tbody>{result.rows.map((row,i) => <tr key={i}>{row.map((v,j) => <td key={j}>{v ?? <em>NULL</em>}</td>)}</tr>)}</tbody>
          </table>
        </div>
      </>}
    </div>
  </div>
}
