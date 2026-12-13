import { useState } from 'react'
import type { ExplorerColumn } from './api/exploration'
import { request } from './api/imports'
import type { Target } from './api/transformations'
import { Button, Checkbox, Input, Select } from './ui/controls'

type Suggestion = { source: string; canonical: string; count: number; frequency: number; similarity: number }
type Suggestions = Target & { suggestions: Suggestion[]; considered: number; distinct: number }
type Mapping = { source_text?: string; target: { kind: string; value: string } }

function path(target: Target, action: string) {
  return `datasets/${target.dataset_id}/quality/${action}?version_id=${target.version_id}`
}

export function SuggestionsPanel({ target, column, mappings, change }: {
  target: Target; column: string; mappings: Mapping[]; change: (next: Mapping[]) => void
}) {
  const [threshold, setThreshold] = useState('0.85')
  const [data, setData] = useState<Suggestions>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function find() {
    setBusy(true)
    setError('')
    try {
      setData(await request<Suggestions>(path(target, 'clusters') + '&' + new URLSearchParams({ column_id: column, threshold }), {}))
    } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  return <details><summary>Suggest similar labels</summary>
    <p>Similarity does not establish equivalence. Only checked mappings enter the preview. Changing the threshold keeps approved selections.</p>
    <Input label="Minimum similarity (0.6–1)" value={threshold} disabled={busy} onChange={e => { setThreshold(e.target.value); setData(undefined) }} />
    <Button disabled={busy} onClick={find}>Compare labels</Button>
    {error && <p role="alert">{error}</p>}
    {data && <p>{data.suggestions.length} suggestions from {data.considered} of {data.distinct} labels. Comparison work is capped.</p>}
    {data?.suggestions.map(s => {
      const selected = mappings.find(m => m.source_text === s.source)
      const rest = mappings.filter(m => m.source_text !== s.source)
      return <Checkbox key={s.source} label={`${JSON.stringify(s.source)} (${s.count}) → ${JSON.stringify(s.canonical)} (${s.frequency}) · ${(100*s.similarity).toFixed(1)}%`}
        checked={!!selected} disabled={!selected && mappings.length >= 100}
        onChange={() => change(selected ? rest : [...rest, { source_text: s.source, target: { kind: 'text', value: s.canonical } }])} />
    })}
    {mappings.map((m, index) => m.source_text != null && <div key={m.source_text}>
      <Input label={'Map ' + JSON.stringify(m.source_text) + ' to'} value={m.target.value}
        onChange={e => change(mappings.map((v,i) => i === index ? { ...v, target: { kind: 'text', value: e.target.value } } : v))} />
      <Button variant="quiet" onClick={() => change(mappings.filter(v => v !== m))}>Exclude</Button>
    </div>)}
  </details>
}

type Rule = Record<string, string | string[] | number>
type Result = Target & { violations: number; checked: number; skipped: number; page: number; rule: Rule
  evidence: { position: number; row_id: string; value: { text: string | null }; other?: { text: string | null } }[] }

export function ValidationPanel({ target, columns }: { target: Target; columns: ExplorerColumn[] }) {
  const [rule, setRule] = useState<Rule>({ column: columns[0]?.name ?? '', kind: 'required' })
  const [result, setResult] = useState<Result>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [source, setSource] = useState('')
  function update(next: Rule) { setResult(undefined); setError(''); setRule(next) }
  async function check(page: number, body: Rule = rule) {
    setBusy(true)
    setError('')
    setResult(undefined)
    try {
      const data = await request<Result>(path(target, 'validate') + '&page=' + page, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Refyn-Import': '1' }, body: JSON.stringify(body),
      })
      setRule(data.rule)
      setResult(data)
    } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  const names = columns.map(c => c.name)
  const select = (key: string, label: string, options: string[]) =>
    <Select label={label} value={String(rule[key] ?? options[0])} onChange={e =>
      update({ ...(key === 'kind' ? { column: rule.column } : rule), [key]: e.target.value })}>
      {options.map(v => <option key={v} value={v}>{v || 'Choose a column'}</option>)}
    </Select>
  const field = (key: string, label: string) => <Input label={label} value={String(rule[key] ?? '')}
    onChange={e => update({ ...rule, [key]: e.target.value })} />
  return <details className="quality-section"><summary>Custom validation</summary>
    <p>Read-only checks do not affect the structural score. Only Required checks physical and policy gaps.</p>
    <fieldset disabled={busy} className="prep-fields">
      {select('column', 'Column to check', names)}
      {select('kind', 'Check', ['required','range','allowed','unique','type','length','pattern','date','compare'])}
      {['range','length','date'].includes(String(rule.kind)) && <>{field('low','Inclusive minimum')}{field('high','Inclusive maximum')}</>}
      {rule.kind === 'allowed' && <label>Allowed labels, one per line<textarea value={(rule.allowed as string[] ?? []).join('\n')}
        onChange={e => update({ ...rule, allowed: e.target.value.split('\n') })} /></label>}
      {rule.kind === 'pattern' && field('pattern','Pattern, e.g. ^[A-Z]+$')}
      {rule.kind === 'type' && select('expected','Expected type',['text','integer','decimal','date','datetime','boolean'])}
      {rule.kind === 'compare' && <>{select('comparison','Numerical comparison',['le','lt','ge','gt','eq','ne'])}
        {select('other','Compare with',['',...names])}</>}
      <Button onClick={() => check(1)}>Run check</Button>
      <details><summary>Reuse a rule</summary>
        <label>Paste rule JSON<textarea value={source} onChange={e => setSource(e.target.value)} /></label>
        <Button onClick={() => { try { void check(1, JSON.parse(source)) } catch { setError('Invalid JSON') } }}>Run saved rule</Button>
      </details>
    </fieldset>
    {error && <p role="alert">{error}</p>}
    {result && <>
      <p role="status">{result.violations} violations · {result.checked} checked · {result.skipped} skipped</p>
      <a download="refyn-rule.json" href={'data:application/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(result.rule))}>Download rule</a>
      {result.evidence.map(row => <p key={row.row_id}>Row {row.position} · {row.value.text ?? 'Missing'} {row.other?.text}</p>)}
      {result.page > 1 && <Button onClick={() => check(result.page - 1)}>Previous failures</Button>}
      {result.page * 25 < result.violations && <Button onClick={() => check(result.page + 1)}>Next failures</Button>}
    </>}
  </details>
}
