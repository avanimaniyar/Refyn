import type { ExplorerColumn } from './api/exploration'
import type { Parameters } from './api/transformations'
import { Checkbox, Input, Select } from './ui/controls'

const families = {
  Arithmetic: 'add subtract multiply divide percentage condition',
  Dates: 'year month day weekday',
  Text: 'length regex_replace regex_extract remove_prefix remove_suffix split combine substring whitespace unicode',
  Numerical: 'log sqrt equal_width quantile standard minmax robust',
  Encoding: 'one_hot ordinal frequency',
}

export function PreparationFields({ group, columns, params: p, change, disabled }: {
  group: boolean; columns: ExplorerColumn[]; params: Parameters; change: (p: Parameters) => void; disabled: boolean
}) {
  const method = String(p.method ?? '')
  const patch = (values: Parameters) => change({ ...p, ...values, fitted: undefined })
  const field = (key: string, label: string, fallback = '', integer = false) =>
    <Input label={label} type={integer ? 'number' : 'text'} value={String(p[key] ?? fallback)}
      onChange={e => patch({ [key]: integer ? Number(e.target.value) : e.target.value })} />
  const select = (key: string, label: string, choices: string[]) =>
    <Select label={label} value={String(p[key] ?? choices[0])} onChange={e => patch({ [key]: e.target.value })}>
      {choices.map(value => <option key={value}>{value}</option>)}
    </Select>
  const options = columns.map(c => <option key={c.id} value={c.id}>{c.name}</option>)
  const key = group ? 'groups' : 'additional'
  const ids = (p[key] ?? []) as string[]
  const arithmetic = families.Arithmetic.split(' ').includes(method)
  return <fieldset disabled={disabled} className="prep-fields">
    <Select label="Source column" value={String(p.column_id ?? '')} onChange={e => patch({ column_id: e.target.value, [key]: [] })}>
      <option value="">Choose a column</option>{options}
    </Select>
    <Select label="Method" value={method} onChange={e => change({ column_id: p.column_id, method: e.target.value,
      ...(group ? { minimum: 2, fallback: 'leave', missing_keys: 'leave', groups: ids } : { name: p.name }) })}>
      <option value="">Choose a method</option>
      {Object.entries(group ? { Statistics: 'mean median mode' } : families).map(([label, methods]) =>
        <optgroup key={label} label={label}>{methods.split(' ').map(m =>
          <option key={m} value={m}>{m.replaceAll('_', ' ')}</option>)}</optgroup>)}
    </Select>
    {method && <>
      {(group || method === 'combine') && <fieldset><legend>{group ? 'Group by' : 'Append in selection order'}</legend>
        {columns.filter(c => c.id !== p.column_id).map(c => <Checkbox key={c.id} label={c.name} checked={ids.includes(c.id)}
          onChange={() => patch({ [key]: ids.includes(c.id) ? ids.filter(id => id !== c.id) : [...ids, c.id] })} />)}
      </fieldset>}
      {group ? <>
        <p>Physical gaps and policy exclusions are targets. An indicator marks original gaps, including those left unfilled.</p>
        {field('minimum', 'Minimum valid observations', '2', true)}
        {select('fallback', 'Insufficient group or tie', ['leave', 'global', 'reject'])}
        {select('missing_keys', 'Missing group keys', ['leave', 'include', 'fallback'])}
        <Input label="Optional indicator column name" value={String(p.indicator ?? '')} onChange={e => patch({ indicator: e.target.value || null })} />
      </> : <>
        {field('name', 'New column name or prefix')}
        {arithmetic && <>
          <Select label="Right operand" value={String(p.other ?? '')} onChange={e => patch({ other: e.target.value || null, constant: null })}>
            <option value="">Constant</option>{options}
          </Select>
          {!p.other && field('constant', 'Numerical constant')}
          {method === 'condition' && <>{select('comparison', 'Comparison', ['gt','ge','eq','ne','lt','le'])}
            {field('yes', 'If true', 'Yes')}{field('no', 'If false', 'No')}</>}
        </>}
        {method.startsWith('regex') && <>{field('pattern', 'Pattern, e.g. [A-Z]+')}
          {method === 'regex_replace' && field('replacement', 'Literal replacement')}</>}
        {['split','combine','remove_prefix','remove_suffix'].includes(method) && field('delimiter', 'Delimiter or affix')}
        {method === 'split' && field('parts', 'Output columns (2–16)', '2', true)}
        {method === 'substring' && <>{field('start', 'Start (zero based)', '0', true)}{field('length', 'Length', '1', true)}</>}
        {method === 'unicode' && select('normalization', 'Normalization', ['NFC','NFKC','NFD','NFKD'])}
        {['equal_width','quantile'].includes(method) && field('bins', 'Bins (2–50)', '4', true)}
        {method === 'ordinal' && <label>Exact labels, lowest first, one per line<textarea value={((p.order ?? []) as string[]).join('\n')}
          onChange={e => patch({ order: e.target.value.split('\n') })} /></label>}
        {select('failures', 'Invalid result', ['reject','null'])}
      </>}
      {(group ? method !== 'mode' : arithmetic || families.Numerical.split(' ').includes(method) || method === 'frequency') &&
        <Checkbox label={group ? 'Allow rounding of non-terminating means' : 'Use 34 significant digits (required for scaling, bins, frequency, log and sqrt)'}
          checked={Boolean(p.allow_rounding)} onChange={() => patch({ allow_rounding: !p.allow_rounding })} />}
    </>}
  </fieldset>
}
