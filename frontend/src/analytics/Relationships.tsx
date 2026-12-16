import { Associations } from './Decision'
import { useState } from 'react'
import type { Matrix, Scatter } from '../api/analytics'
import type { ExplorerColumn } from '../api/exploration'
import { Checkbox, Select } from '../ui/controls'
import { Table } from '../ui/presentation'
import { chartText, compactLabel, palette, Plot } from './Plot'
import { categoryName, ColumnSelect, CoverageNote, ExactNumber, number, Result, useAnalytics } from './shared'
import type { Context } from './shared'

const yearAxis = (name: string) => /(^|[^a-z])year([^a-z]|$)/i.test(name) ? { tickformat: 'd', separatethousands: false } : {}

function ScatterResult({ context, query }: { context: Context; query: string }) {
  const result = useAnalytics<Scatter>(context, 'scatter', query)
  const data = result.data
  if (!data) return <Result {...result}>{null}</Result>
  const groups = data.groups.length ? data.groups.map((group, index) => ({
    name: categoryName(group), points: data.points.filter(point => point.group === index),
  })) : [{ name: 'Complete pairs', points: data.points }]
  return <>
    <CoverageNote coverage={data.coverage} label="Complete pairs" />
    <p>{data.sampled
      ? `Showing a deterministic sample of ${number(data.points.length)} of ${number(data.coverage.valid)} complete pairs. Correlations use all eligible pairs.`
      : `Showing all ${number(data.points.length)} complete pairs.`}</p>
    {data.points.length ? <>
      <Plot label={`Scatter plot of ${data.x.name} and ${data.y.name}`} traces={groups.map((group, index) => ({
        type: 'scatter', mode: 'markers', name: chartText(group.name),
        x: group.points.map(point => point.x), y: group.points.map(point => point.y),
        customdata: group.points.map(point => point.position),
        marker: { color: palette[index], size: 6, opacity: 0.72 },
        hovertemplate: `Row %{customdata}<br>${chartText(data.x.name)} %{x}<br>${chartText(data.y.name)} %{y}<extra>%{fullData.name}</extra>`,
      }))} legend={data.groups.length > 0} xAxis={{ ...yearAxis(data.x.name), title: { text: compactLabel(data.x.name) } }}
        yAxis={{ ...yearAxis(data.y.name), title: { text: compactLabel(data.y.name) } }} />
      <details><summary>Plotted pair examples ({Math.min(data.points.length, 20)})</summary>
        <Table caption="Complete pair examples">
          <thead><tr><th scope="col">Row</th><th scope="col">X · {data.x.name}</th><th scope="col">Y · {data.y.name}</th></tr></thead>
          <tbody>{data.points.slice(0, 20).map(point => <tr key={point.position}><th scope="row">{point.position}</th>
            <td><ExactNumber value={point.x} /></td><td><ExactNumber value={point.y} /></td></tr>)}</tbody>
        </Table>
      </details>
    </> : <p>No complete numerical pairs are available.</p>}
  </>
}

function ScatterPicker({ context, numerical, categorical, maxPoints }: {
  context: Context; numerical: ExplorerColumn[]; categorical: ExplorerColumn[]; maxPoints: number
}) {
  const [x, setX] = useState(numerical[0]?.id ?? '')
  const [y, setY] = useState(numerical[1]?.id ?? '')
  const [group, setGroup] = useState('')
  const [limit, setLimit] = useState(String(maxPoints))
  const choices = [...new Set([500, 1000, 2500, maxPoints].filter(value => value <= maxPoints))]
  const query = new URLSearchParams({ x, y, limit })
  if (group) query.set('group', group)
  return <section className="analytics-panel"><h2>Scatter plot</h2>
    {x && y ? <>
      <div className="analytics-controls">
        <ColumnSelect label="X variable" columns={numerical} value={x} change={setX} />
        <ColumnSelect label="Y variable" columns={numerical} value={y} change={setY} />
        <ColumnSelect label="Color by" columns={categorical} optional="No grouping" value={group} change={setGroup} />
        <Select label="Displayed point limit" value={limit} onChange={event => setLimit(event.target.value)}>
          {choices.map(value => <option key={value} value={value}>{number(value)}</option>)}
        </Select>
      </div>
      <ScatterResult context={context} query={query.toString()} />
    </> : <p>At least two numerical columns are required for the scatter plot.</p>}
  </section>
}

function contrast(coefficient: number | null) {
  if (coefficient === null) return '#454047'
  const center = [247, 244, 243]
  const edge = coefficient < 0 ? [36, 98, 99] : [102, 59, 83]
  const weights = [0.2126, 0.7152, 0.0722]
  const luminance = center.reduce((sum, channel, i) => {
    const mixed = (channel + (edge[i] - channel) * Math.abs(coefficient)) / 255
    return sum + weights[i] * (mixed <= 0.04045 ? mixed / 12.92 : ((mixed + 0.055) / 1.055) ** 2.4)
  }, 0)
  return luminance < 0.179 ? '#fff' : '#181619'
}

function MatrixResult({ context, selected, method }: { context: Context; selected: string[]; method: string }) {
  const result = useAnalytics<Matrix>(context, 'correlation', new URLSearchParams([['method', method.toLowerCase()], ...selected.map(id => ['column_ids', id])]).toString())
  const data = result.data
  const indexes = data?.columns.map((_, i) => i) ?? []
  const hover = data?.cells.map((row, i) => row.map((cell, j) => ({
    variables: `${data.columns[i].name} and ${data.columns[j].name}`,
    coefficient: cell.coefficient === null ? 'Unavailable' : `${method} ${cell.coefficient}`,
    pairs: number(cell.pairs), reason: cell.reason ?? undefined,
  })))
  return <Result {...result}>{data && <>
    {method !== 'Covariance' && <p className="analytics-coverage">Teal indicates negative correlation, plum positive and white near zero. The table below lists each coefficient and its complete pair count.</p>}
    {method !== 'Covariance' && <Plot label={method + ' correlation heatmap'} plotBackground="#dedbe0" cellHover={hover} traces={[
      { type: 'heatmap', x: indexes, y: indexes, hoverinfo: 'skip',
        z: data.cells.map(row => row.map(cell => cell.coefficient)), zmin: -1, zmax: 1,
        colorscale: [[0, '#246263'], [0.5, '#f7f4f3'], [1, '#663b53']], xgap: 1, ygap: 1,
        colorbar: { title: { text: method }, tickvals: [-1, 0, 1], thickness: 10, xpad: 4 },
      },
    ]} annotations={data.cells.flatMap((row, y) => row.map((cell, x) => ({
      x, y, text: cell.coefficient === null ? '—' : (Math.abs(cell.coefficient) < 0.005 ? 0 : cell.coefficient).toFixed(2),
      showarrow: false, captureevents: false, font: { size: 11, color: contrast(cell.coefficient) },
    })))} xAxis={{ tickmode: 'array', tickvals: indexes, ticktext: data.columns.map(col => compactLabel(col.name, 18)), tickangle: -25 }}
      yAxis={{ tickmode: 'array', tickvals: indexes, ticktext: data.columns.map(col => compactLabel(col.name, 18)), autorange: 'reversed' }}
      height={Math.max(280, indexes.length * 32 + 125)} minWidth={indexes.length > 4 ? indexes.length * 57 + 140 : undefined} />}
    {data.cells.some(row => row.some(cell => cell.coefficient === null)) && <p className="analytics-coverage">— indicates an unavailable coefficient.</p>}
    <Table caption={method === 'Covariance' ? 'Sample covariance and pair counts' : method + ' coefficients and pair counts'} className="analytics-correlation-table">
      <thead><tr><th scope="col">Variable</th>{data.columns.map(column => <th key={column.id} scope="col">{column.name}</th>)}</tr></thead>
      <tbody>{data.cells.map((row, index) => <tr key={data.columns[index].id}>
        <th scope="row">{data.columns[index].name}</th>{row.map((cell, col) => <td key={data.columns[col].id}>
          <ExactNumber value={cell.coefficient} /> <span className="analytics-cell-note">n = {number(cell.pairs)}</span>{cell.excluded != null && <span className="analytics-cell-note">{cell.excluded} excluded</span>}
          {cell.interval && <span className="analytics-cell-note">95% CI {cell.interval.map(v => number(v)).join(' to ')}</span>}
          {cell.reason && <span className="analytics-cell-note">{cell.reason}</span>}
        </td>)}</tr>)}</tbody>
    </Table>
  </>}</Result>
}

function CorrelationPicker({ context, numerical, maximum }: { context: Context; numerical: ExplorerColumn[]; maximum: number }) {
  const [method, setMethod] = useState('Pearson')
  maximum = method === 'Kendall' ? Math.min(4, maximum) : maximum
  const [ids, setIds] = useState(numerical.slice(0, Math.min(4, maximum)).map(column => column.id))
  return <section className="analytics-panel matrix-panel"><h2>Pairwise relationships</h2>
    <Select label="Matrix method" value={method} onChange={event => setMethod(event.target.value)}>
      {['Pearson','Spearman','Kendall','Covariance'].map(name => <option key={name}>{name}</option>)}</Select>
    <p className="analytics-coverage">{method === 'Pearson' ? 'Approximate 95% Fisher intervals require at least four independent pairs, approximate bivariate normality and a nonperfect correlation.' :
      method === 'Spearman' ? 'Monotonic association using average ranks for ties.' : method === 'Kendall' ? 'Tau-b adjusts for ties on both axes. Up to four columns and 20,000 complete pairs.' :
      'Sample covariance uses n minus one and depends on measurement units.'}</p>
    <p>Each coefficient uses all complete pairs for those two variables. Association alone cannot establish causation or statistical significance.</p>
    {numerical.length >= 2 ? <>
      <fieldset className="analytics-matrix-options"><legend>Correlation columns ({ids.length} of {maximum} allowed)</legend>
        {numerical.map(column => <Checkbox key={column.id} label={column.name} checked={ids.includes(column.id)}
          disabled={ids.length >= maximum && !ids.includes(column.id)}
          onChange={event => setIds(previous => event.target.checked ? [...previous, column.id] : previous.filter(id => id !== column.id))} />)}
      </fieldset>
      {ids.length > maximum ? <p>Reduce selection to {maximum} {maximum === 1 ? 'column' : 'columns'}.</p> : ids.length >= 2 ? <MatrixResult context={context} selected={ids} method={method} /> : <p>Select at least two columns.</p>}
    </> : <p>At least two numerical columns are required.</p>}
  </section>
}

export function Relationships({ context, numerical, categorical, maxPoints, maxColumns }: {
  context: Context; numerical: ExplorerColumn[]; categorical: ExplorerColumn[]; maxPoints: number; maxColumns: number
}) {
  return <div className="analytics-pair">
    <ScatterPicker context={context} numerical={numerical} categorical={categorical} maxPoints={maxPoints} />
    {categorical.length > 0 && (numerical.length > 0 || categorical.length > 1) && <Associations context={context} categorical={categorical} numerical={numerical} />}
    <CorrelationPicker context={context} numerical={numerical} maximum={maxColumns} />
  </div>
}
