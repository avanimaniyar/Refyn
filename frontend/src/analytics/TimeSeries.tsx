import { useState } from 'react'
import type { Series } from '../api/analytics'
import type { ExplorerColumn } from '../api/exploration'
import { Select } from '../ui/controls'
import { Table } from '../ui/presentation'
import { compactLabel, palette, Plot } from './Plot'
import { ColumnSelect, CoverageNote, ExactNumber, number, Result, useAnalytics } from './shared'
import type { Context } from './shared'

const methods: Record<string, string> = { count: 'Count rows', sum: 'Sum', mean: 'Mean', median: 'Median', min: 'Minimum', max: 'Maximum' }

function SeriesResult({ context, query }: { context: Context; query: string }) {
  const result = useAnalytics<Series>(context, 'time-series', query)
  const data = result.data
  const points = data?.periods.flatMap(period => period.gap_before ? [{ ...period, value: null }, period] : [period]) ?? []
  return <Result {...result}>{data && <>
    <CoverageNote coverage={data.date_coverage} label="Dates" />
    {data.measure_coverage && <CoverageNote coverage={data.measure_coverage} label="Measure observations with valid dates" />}
    <p>{data.timezone} · {methods[data.aggregation]} · {number(data.periods.length)} periods.
      {data.interval === 'weekly' && ' Weeks start Monday.'} Periods without observations are omitted. Lines break across missing periods.</p>
    {data.unavailable_periods > 0 && <p>{number(data.unavailable_periods)} period values are unavailable because a measure had no eligible values or exceeded analytical precision.</p>}
    {data.periods.length ? <>
      {data.periods.some(period => period.value !== null) && <Plot label="Time-series line chart" traces={[{
        type: 'scatter', mode: 'lines+markers', x: points.map(period => period.start), y: points.map(period => period.value),
        connectgaps: false, line: { color: palette[0] }, marker: { color: palette[0], size: 5 },
        customdata: points.map(period => [period.rows, period.valid]),
        hovertemplate: '%{x|%Y-%m-%d}<br>Value %{y}<br>%{customdata[1]} eligible of %{customdata[0]} rows<extra></extra>',
      }]} xAxis={{ type: 'date', tickformat: data.interval === 'yearly' ? '%Y' : undefined, title: { text: 'Period start' } }}
        yAxis={{ title: { text: compactLabel(data.measure ? `${methods[data.aggregation]} · ${data.measure.name}` : 'Rows') } }} />}
      <details open={data.periods.length <= 12}><summary>Time-series data</summary>
        <div className="analytics-series-table"><Table caption="Time-series periods">
          <thead><tr><th scope="col">Period start</th><th scope="col">Rows</th><th scope="col">Eligible</th><th scope="col">Aggregate</th></tr></thead>
          <tbody>{data.periods.map(period => <tr key={period.start}><th scope="row">{period.start}</th>
            <td>{number(period.rows)}</td><td>{number(period.valid)}</td><td><ExactNumber value={period.value} /></td></tr>)}</tbody>
        </Table></div>
      </details>
    </> : <p>No valid dates are available under this configuration.</p>}
  </>}</Result>
}

export function TimeSeries({ context, dates, numerical }: { context: Context; dates: ExplorerColumn[]; numerical: ExplorerColumn[] }) {
  const [date, setDate] = useState(dates[0]?.id ?? '')
  const [measure, setMeasure] = useState(numerical[0]?.id ?? '')
  const [interval, setInterval] = useState('monthly')
  const [aggregation, setAggregation] = useState('count')
  const query = new URLSearchParams({ date_column: date, interval, aggregation })
  if (aggregation !== 'count') query.set('measure', measure)
  return <section className="analytics-panel"><h2>Aggregate by time</h2>
    {date ? <>
      <div className="analytics-controls">
        <ColumnSelect label="Date column" columns={dates} value={date} change={setDate} />
        <Select label="Grouping interval" value={interval} onChange={event => setInterval(event.target.value)}>
          <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option><option value="yearly">Yearly</option>
        </Select>
        <Select label="Aggregation" value={aggregation} onChange={event => setAggregation(event.target.value)}>
          {Object.entries(methods).filter(([key]) => key === 'count' || numerical.length > 0)
            .map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </Select>
        {aggregation !== 'count' && <ColumnSelect label="Numerical measure" columns={numerical} value={measure} change={setMeasure} />}
      </div>
      <SeriesResult context={context} query={query.toString()} />
    </> : <p>No compatible date or datetime columns are available in this version.</p>}
  </section>
}
