import { useState } from 'react'
import type { Distribution, Frequencies } from '../api/analytics'
import type { ExplorerColumn } from '../api/exploration'
import { ValueLabel } from '../exploration/Inspector'
import { Checkbox, Input, Select } from '../ui/controls'
import { Table } from '../ui/presentation'
import { compactLabel, palette, Plot, chartText } from './Plot'
import { categoryName, ColumnSelect, CoverageNote, ExactNumber, number, percentage, Result, useAnalytics } from './shared'
import type { Context } from './shared'

function NumericalResult({ context, column, bins }: { context: Context; column: string; bins: number }) {
  const result = useAnalytics<Distribution>(context, 'distribution', new URLSearchParams({ column_id: column, bins: String(bins) }).toString())
  return <Result {...result}>{result.data && <>
    <CoverageNote coverage={result.data.coverage} />
    <div className="analytics-pair"><Histogram {...result.data} /><BoxPlot {...result.data} /></div>
  </>}</Result>
}

function Histogram({ bins, column }: Pick<Distribution, 'bins' | 'column'>) {
  const ranges = bins.map((bin, i) => bin.lower === bin.upper ? `{${bin.lower}}`
    : `[${bin.lower}, ${bin.upper}${i === bins.length - 1 ? ']' : ')'}`)
  const low = bins[0]?.lower ?? 0
  const high = bins.at(-1)?.upper ?? low
  const span = high - low
  const scale = Math.max(Math.abs(low), Math.abs(high)) || 1
  // Normalize only when binary64 geometry or Plotly's numeric axes cannot safely use the raw domain.
  const normalized = scale > 1e250 || scale < 1e-250 || (span > 0 && (span < 1e-250 || span / scale < 1e-12)) || !Number.isFinite(span)
  const coordinate = (value: number) => !normalized ? value : span === 0 ? 0
    : Number.isFinite(span) ? (value - low) / span : (value / scale - low / scale) / (high / scale - low / scale)
  const bounds = [low, ...bins.map(bin => bin.upper)]
  const ticks = span === 0 ? [low] : bounds.filter((_, i) => i === bounds.length - 1 || i % Math.ceil(bounds.length / 4) === 0)
  const widths = bins.map(bin => coordinate(bin.upper) - coordinate(bin.lower))
  return <section className="analytics-chart-group">
    <h3>Histogram</h3>
    <p>Each bin includes its lower boundary. Only the final bin also includes its upper boundary.</p>
    {bins.length ? <>
      <Plot label={`Histogram of ${column.name}`} traces={[{
        ...(span === 0 ? { type: 'scatter', mode: 'markers' } : { type: 'bar', width: widths }),
        x: bins.map((bin, index) => coordinate(bin.lower) + widths[index] / 2),
        y: bins.map(bin => bin.count), customdata: ranges,
        marker: { color: palette[0], size: 10 },
        hovertemplate: '%{customdata}<br>Count %{y}<extra></extra>',
      }]} xAxis={{ title: { text: compactLabel(column.name) }, type: 'linear',
        ...(span !== 0 ? { range: [coordinate(low), coordinate(high)] } : {}),
        ...(normalized ? { tickmode: 'array', tickvals: ticks.map(coordinate), ticktext: ticks.map(number) } : {}) }}
        yAxis={{ title: { text: 'Frequency' }, rangemode: 'tozero' }} />
      <details><summary>Histogram boundaries and counts</summary>
        <Table caption="Histogram bin data"><thead><tr><th scope="col">Bin</th><th scope="col">Bounds</th><th scope="col">Count</th></tr></thead>
          <tbody>{bins.map((bin, i) => <tr key={i}><th scope="row">{i + 1}</th><td>{ranges[i]}</td><td>{number(bin.count)}</td></tr>)}</tbody>
        </Table>
      </details>
    </> : <p>No finite observations are available for this histogram.</p>}
  </section>
}

function BoxPlot({ box, column }: Pick<Distribution, 'box' | 'column'>) {
  return <section className="analytics-chart-group">
    <h3>Box plot</h3>
    <p>Whiskers reach observations within the 1.5 × IQR fences. Flagged extremes can be legitimate.</p>
    {box.reason && <p className="review-notice" data-tone="info">{box.reason}</p>}
    {box.lower_whisker !== null && box.upper_whisker !== null && <Plot label={`Box plot of ${column.name}`} traces={[
      { type: 'box', x: ['Distribution'], q1: [box.q1], median: [box.median], q3: [box.q3],
        lowerfence: [box.lower_whisker], upperfence: [box.upper_whisker], boxpoints: false,
        marker: { color: palette[0] }, name: chartText(column.name) },
      { type: 'scatter', mode: 'markers', x: box.examples.map(() => 'Distribution'), y: box.examples.map(item => item.value),
        customdata: box.examples.map(item => item.position), marker: { color: palette[4], size: 7 },
        hovertemplate: 'Row %{customdata}<br>%{y}<extra>Potential extreme</extra>' },
    ]} xAxis={{ showticklabels: false }} yAxis={{ title: { text: compactLabel(column.name) } }} />}
    <details><summary>Quartiles and whiskers{box.flagged !== null && ` · ${number(box.flagged)} flagged`}</summary>
    <Table caption="Box plot statistics">
      <thead><tr>{['Q1', 'Median', 'Q3', 'IQR', 'Lower whisker', 'Upper whisker', 'Potential extremes'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
      <tbody><tr>{[box.q1, box.median, box.q3, box.iqr, box.lower_whisker, box.upper_whisker, box.flagged].map((value, i) => <td key={i}><ExactNumber value={value} /></td>)}</tr></tbody>
    </Table>
    </details>
    {!!box.examples.length && <details><summary>Potential extremes ({number(box.examples.length)} of {number(box.flagged)})</summary>
      <Table caption="Potential extreme observations">
        <thead><tr><th scope="col">Row position</th><th scope="col">Stored value</th></tr></thead>
        <tbody>{box.examples.map(item => <tr key={item.position}><th scope="row">{item.position}</th><td><ValueLabel value={item.stored} /></td></tr>)}</tbody>
      </Table>
    </details>}
  </section>
}

function Numerical({ context, columns, maxBins }: { context: Context; columns: ExplorerColumn[]; maxBins: number }) {
  const [column, setColumn] = useState(columns[0]?.id ?? '')
  const [bins, setBins] = useState('16')
  const valid = Number.isInteger(Number(bins)) && Number(bins) >= 1 && Number(bins) <= maxBins
  return <section className="analytics-panel"><h2>Numerical distributions</h2>
    {column ? <>
      <div className="analytics-controls">
        <ColumnSelect label="Numerical column" columns={columns} value={column} change={setColumn} />
        <Input label="Histogram bins" type="number" min={1} max={maxBins} value={bins} onChange={event => setBins(event.target.value)} />
      </div>
      {valid ? <NumericalResult context={context} column={column} bins={Number(bins)} /> : <p>Enter a whole number from 1 to {maxBins}.</p>}
    </> : <p>No numerical columns are available in this version.</p>}
  </section>
}

function CategoryResult({ context, query, percent }: { context: Context; query: string; percent: boolean }) {
  const result = useAnalytics<Frequencies>(context, 'categories', query)
  const data = result.data
  const labels = data?.categories.map(categoryName) ?? []
  const ticks = labels.map((_, index) => index)
  return <Result {...result}>{data && <>
    <p>Percentages use {number(data.denominator)} observations · {number(data.distinct)} distinct stored categories · {number(data.missing)} missing.</p>
    {data.omitted_distinct > 0 && <p>Other contains {number(data.omitted_distinct)} omitted {data.omitted_distinct === 1 ? 'category' : 'categories'}.</p>}
    {data.categories.length ? <>
      <Plot label={`Category frequencies for ${data.column.name}`} traces={[{
        type: 'bar', orientation: 'h', y: ticks,
        x: data.categories.map(category => percent ? category.percent : category.count),
        customdata: data.categories.map((item, i) => [chartText(labels[i]), item.count, [percentage(item.percent), item.percent === null ? '' : `Exact ${item.percent}%`].filter(Boolean).join('<br>')]),
        marker: { color: data.categories.map(item => item.kind === 'value' ? palette[0] : '#82767d') },
        hovertemplate: '%{customdata[0]}<br>%{customdata[1]} observations<br>%{customdata[2]}<extra></extra>',
      }]} xAxis={{ title: { text: percent ? 'Percent' : 'Frequency' }, rangemode: 'tozero' }}
        yAxis={{ tickmode: 'array', tickvals: ticks, ticktext: labels.map((label, i) => {
          const short = compactLabel(label, 22)
          return labels.some((other, j) => j !== i && compactLabel(other, 22) === short) ? (i + 1) + '. ' + short : short
        }),
          autorange: 'reversed' }} height={Math.max(180, 86 + ticks.length * 22)} />
      <Table caption="Category frequencies">
        <thead><tr><th scope="col">Category</th><th scope="col">Count</th><th scope="col">Percent</th></tr></thead>
        <tbody>{data.categories.map((item, i) => <tr key={i}><th scope="row">{labels[i]}</th><td>{number(item.count)}</td><td><ExactNumber value={item.percent} percent /></td></tr>)}</tbody>
      </Table>
    </> : <p>No categories are available under this configuration.</p>}
  </>}</Result>
}

function Categorical({ context, columns, maximum }: { context: Context; columns: ExplorerColumn[]; maximum: number }) {
  const [column, setColumn] = useState(columns.find(item => item.logical_type === 'categorical')?.id ?? columns[0]?.id ?? '')
  const [top, setTop] = useState('10')
  const [order, setOrder] = useState('frequency')
  const [include, setInclude] = useState(false)
  const [percent, setPercent] = useState(false)
  const valid = Number.isInteger(Number(top)) && Number(top) >= 1 && Number(top) <= maximum
  const query = new URLSearchParams({ column_id: column, top, order, include_missing: String(include) }).toString()
  return <section className="analytics-panel"><h2>Categorical frequencies</h2>
    {column ? <>
      <div className="analytics-controls">
        <ColumnSelect label="Categorical column" columns={columns} value={column} change={setColumn} />
        <Select label="Category order" value={order} onChange={event => setOrder(event.target.value)}>
          <option value="frequency">Frequency first</option><option value="asc">Category ascending</option><option value="desc">Category descending</option>
        </Select>
        <Input label="Top categories" type="number" min={1} max={maximum} value={top} onChange={event => setTop(event.target.value)} />
        <Select label="Bar chart metric" value={percent ? 'percent' : 'count'} onChange={event => setPercent(event.target.value === 'percent')}>
          <option value="count">Count</option><option value="percent">Percent</option>
        </Select>
        <Checkbox label="Include missing values" checked={include} onChange={event => setInclude(event.target.checked)} />
      </div>
      {valid ? <CategoryResult context={context} query={query} percent={percent} /> : <p>Enter a whole number from 1 to {maximum}.</p>}
    </> : <p>No compatible categorical columns are available in this version.</p>}
  </section>
}

export function Distributions({ context, numerical, categorical, maxBins, maxCategories }: {
  context: Context; numerical: ExplorerColumn[]; categorical: ExplorerColumn[]; maxBins: number; maxCategories: number
}) {
  return <div className="analytics-stack">
    <Numerical context={context} columns={numerical} maxBins={maxBins} />
    <Categorical context={context} columns={categorical} maximum={maxCategories} />
  </div>
}
