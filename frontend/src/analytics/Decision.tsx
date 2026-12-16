import { useState } from 'react'
import type { ExplorerColumn } from '../api/exploration'
import { Select } from '../ui/controls'
import { Table } from '../ui/presentation'
import { ColumnSelect, ExactNumber, Result, number, useAnalytics } from './shared'
import type { Context } from './shared'

type Row = Record<string, string | number | null>
type Response = { dataset_id: string; version_id: string }
type Props = { context: Context; numerical: ExplorerColumn[] }
type Simulation = Response & { scenarios: Row[]; distributions: Row[]; bins: Row[]; excluded: number }
type Gaps = Response & { rates: Row[]; names: string[]; matrix: Row[]; rows: Row[]; patterns: Row[]; groups: Row[]; difference: number | null }

function Results({ caption, rows }: { caption: string; rows: Row[] }) {
  const keys = Array.from(new Set(rows.flatMap(row => Object.keys(row))))
  return <Table caption={caption} className="analytics-scenario-table"><thead><tr>{keys.map(key => <th key={key} scope="col">{key[0].toUpperCase() + key.slice(1).replaceAll('_', ' ')}</th>)}</tr></thead>
    <tbody>{rows.map((row, i) => <tr key={i}>{keys.map(key => <td key={key}>{typeof row[key] === 'number'
      ? <><ExactNumber value={row[key]} />{['pearson', 'spearman', 'kendall'].includes(key) &&
        <span className="coefficient-scale" aria-hidden="true"><span style={{ left: (50 + Math.min(0, row[key]) * 50) + '%',
          width: Math.abs(row[key]) * 50 + '%', background: row[key] < 0 ? '#246263' : '#663b53' }} /></span>}</> : row[key] ?? 'Unavailable'}</td>)}</tr>)}</tbody></Table>
}

function clean(context: Context, column: string, operation: string) {
  return '/workspace/clean?' + new URLSearchParams({ column, operation, version: context.version })
}

export function Robust({ context, numerical }: Props) {
  const [column, set] = useState(numerical[0].id)
  const result = useAnalytics<Response & { stats: Row }>(context, 'robust', 'column=' + column)
  return <section className="analytics-panel"><h2>Robust statistics</h2>
    <ColumnSelect columns={numerical} label="Measurement" value={column} change={set} />
    <Result {...result}>{result.data?.stats && <Results caption="Observed values" rows={[result.data.stats]} />}</Result>
    <p className="analytics-coverage">Skewness and excess kurtosis use adjusted sample estimates. Each tail uses 10% rounded down. Trimming drops those observations from the calculation. Winsorizing caps them at the nearest retained value. MAD is unscaled. Modified Z requires positive MAD and flags absolute scores above 3.5.</p>
  </section>
}

export function Associations({ context, categorical, numerical }: Props & { categorical: ExplorerColumn[] }) {
  const [method, choose] = useState(numerical.length ? 'eta' : 'cramer')
  const [x, setX] = useState(categorical[0].id)
  const [selected, setY] = useState('')
  const options = method === 'eta' ? numerical : categorical.filter(c => c.id !== x)
  const y = options.find(c => c.id === selected)?.id ?? options[0]?.id
  return <section className="analytics-panel"><h2>Category associations</h2>
    <div className="analytics-controls"><Select label="Effect size" value={method} onChange={e => choose(e.target.value)}>
      <option value="eta" disabled={!numerical.length}>Eta-squared</option><option value="cramer" disabled={categorical.length < 2}>Corrected Cramér’s V</option></Select>
      <ColumnSelect columns={categorical} label="Category" value={x} change={setX} />
      <ColumnSelect columns={options} label="Compare with" value={y} change={setY} /></div>
    {y && <Effect context={context} query={new URLSearchParams({ method, x, y }).toString()} />}
    <p className="analytics-coverage">{method === 'eta' ? 'Fraction of observed variance between groups. Many small groups can inflate this estimate.' : 'Bias-corrected strength of association from a contingency table. Sparse cells can be unstable.'} Neither measure establishes significance or causation. Constant or entirely unique grouping variables are unavailable.</p>
  </section>
}

function Effect({ context, query }: { context: Context; query: string }) {
  const result = useAnalytics<Response & { value: number | null; pairs: number; excluded: number; groups: number }>(context, 'association', query)
  const d = result.data
  return <Result {...result}>{d && d.pairs != null && <Results caption="Complete observations" rows={[{ value: d.value, pairs: d.pairs, excluded: d.excluded, groups: d.groups }]} />}</Result>
}

export function Sensitivity({ context, numerical, initial }: Props & { initial: string[] }) {
  const [x, setX] = useState(initial[0] ?? numerical[0].id)
  const [selected, setY] = useState(initial[1] ?? numerical[numerical.length - 1].id)
  const others = numerical.filter(c => c.id !== x)
  const y = others.find(c => c.id === selected)?.id ?? others[0].id
  const result = useAnalytics<Simulation>(context, 'sensitivity', new URLSearchParams({ x, y }).toString())
  const data = result.data
  const baseline = data?.scenarios?.[0]?.pearson
  const changed = data?.scenarios?.slice(1, 4).find(row => typeof baseline === 'number' && typeof row.pearson === 'number' &&
    Number(row.pairs) >= 20 && Math.abs(row.pearson - baseline) >= 0.15)
  return <section className="analytics-panel"><h2>Decision sensitivity</h2>
    <p>Compare alternatives without changing this version. Only complete finite pairs enter each correlation.</p>
    <div className="analytics-controls"><ColumnSelect label="Measurement X" columns={numerical} value={x} change={setX} />
      <ColumnSelect label="Measurement Y" columns={others} value={y} change={setY} /></div>
    <Result {...result}>{data?.scenarios && <>
      {changed && <p className="decision-note"><strong>Outlier-sensitive relationship</strong>. Excluding {changed.changed} flagged {changed.changed === 1 ? 'pair' : 'pairs'} changes Pearson from {number(Number(baseline))} to {number(Number(changed.pearson))} across {number(Number(changed.pairs))} retained pairs.</p>}
      <Results caption="Correlation by scenario" rows={data.scenarios} />
      <p className="analytics-coverage">Baseline exclusions: {number(data.excluded)} rows. Teal bars extend left for negative correlations and plum bars right for positive correlations (−1 to +1). Exclusions count pairs flagged on either axis. IQR uses 1.5 times the spread, population Z uses 3 and modified Z uses 3.5. Insufficient observations or zero spread disable that scenario. These comparisons describe association and cannot establish causation. Kendall stops at 20,000 pairs.</p>
      <Results caption="Y distribution under simulated fills" rows={data.distributions} />
      {!!data.bins?.length && <details><summary>Compare shared histogram counts</summary>
        <Results caption="Y observations per bin" rows={data.bins} />
        <p>Intervals include the lower edge. Only the final interval includes both edges.</p></details>}
      <p>Fills count all missing Y cells including policy matches. The entire observed Y column supplies the replacement. Incompatible values stay excluded. Single-value filling can reduce variation.</p>
      <div className="analytics-controls"><a href={clean(context, x, 'treat_outliers')}>Review X outliers</a>
        <a href={clean(context, y, 'treat_outliers')}>Review Y outliers</a>
        <a href={clean(context, y, 'fill_missing')}>Configure physical gap filling</a></div>
    </>}</Result>
  </section>
}

export function Missingness({ context, columns, numerical, initial }: Props & { columns: ExplorerColumn[]; initial?: string }) {
  const [column, set] = useState(initial ?? columns[0].id)
  const [selected, change] = useState('')
  const others = numerical.filter(c => c.id !== column)
  const measure = others.find(c => c.id === selected)?.id ?? others[0]?.id
  const result = useAnalytics<Gaps>(context, 'missingness', new URLSearchParams({ column, ...(measure ? { measure } : {}) }).toString())
  const d = result.data
  return <section className="analytics-panel"><h2>Missingness workbench</h2>
    <p>Physical gaps include null and absent fields. Policy exclusions retain the stored text. These patterns alone cannot distinguish between missing completely at random (MCAR), missing at random (MAR) and missing not at random (MNAR).</p>
    <div className="analytics-controls"><ColumnSelect label="Inspect missingness in" columns={columns} value={column} change={set} />
      {measure && <ColumnSelect label="Compare group values" columns={others} value={measure} change={change} />}
      <a href={clean(context, column, 'set_missing_policy')}>Edit analytical policy</a>
      <a href={clean(context, column, 'fill_missing')}>Review physical gaps</a></div>
    <Result {...result}>{d?.rates && <>
      <div className="analytics-pair"><Results caption="Missingness by column" rows={d.rates} />
        <Results caption="Gaps per row" rows={d.rows} /></div>
      {d.groups.length > 0 && <><Results caption="Comparison by selected column status" rows={d.groups} />
        <p>Standardized difference <ExactNumber value={d.difference} />. Missing minus observed means divided by the root mean of both sample variances.</p></>}
      <Results caption="Most frequent patterns" rows={d.patterns} />
      <p className="analytics-coverage">Patterns and joint counts use the selected column and up to eleven others. Diagonal cells count all gaps in each column. Darker cells indicate a larger share of the row variable’s gaps.</p>
      <Table caption="Co-missingness in shared rows" className="analytics-correlation-table"><thead><tr><th>Column</th>{d.names.map(n => <th key={n}>{n}</th>)}</tr></thead>
        <tbody>{d.names.map(n => <tr key={n}><th scope="row">{n}</th>{d.names.map(m => {
          const item = d.rates.find(r => r.column === n)
          const count = n === m ? Number(item?.physical) + Number(item?.policy) :
            Number(d.matrix.find(r => (r.left === n && r.right === m) || (r.left === m && r.right === n))?.both)
          return <td key={m} style={{ background: 'rgba(97,50,79,' + Math.min(.28, count / Math.max(1, Number(item?.physical) + Number(item?.policy)) * .28) + ')' }}>{number(count)}</td>
        })}</tr>)}</tbody></Table>
    </>}</Result>
  </section>
}
