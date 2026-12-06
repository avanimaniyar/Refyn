import { Fragment } from 'react'
import type { Summary } from '../api/analytics'
import type { NumericStats } from '../api/exploration'
import { ValueLabel } from '../exploration/Inspector'
import { Table } from '../ui/presentation'
import { ExactNumber, number, percentage } from './shared'

const stats: [keyof NumericStats, string][] = [
  ['mean', 'Mean'], ['median', 'Median (Q2)'], ['minimum', 'Min'], ['maximum', 'Max'],
  ['range', 'Range'], ['sample_variance', 'Sample variance'], ['sample_standard_deviation', 'Sample SD'],
  ['q1', 'Q1'], ['q3', 'Q3'], ['iqr', 'IQR'],
]
const headers = (labels: string[]) => <thead><tr>{labels.map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>

function Mode({ modes, mode_count, mode_frequency }: NumericStats) {
  if (!modes.length) return 'Unavailable'
  if (mode_count === 1) return <><ExactNumber value={modes[0]} /> {'\u00b7'} {number(mode_frequency)} each</>
  return <details className="analytics-modes">
    <summary>{number(mode_count)} tied {'\u00b7'} {number(mode_frequency)} each</summary>
    <div>{modes.map((mode, index) => <Fragment key={mode}>{index > 0 && ', '}<ExactNumber value={mode} /></Fragment>)}</div>
    {mode_count > modes.length && <small>Showing first {number(modes.length)} modes</small>}
  </details>
}

export function Statistics({ summary }: { summary: Summary }) {
  const numerical = summary.columns.filter(detail => detail.numeric)
  const categorical = summary.columns.filter(({ column }) => ['categorical', 'text', 'boolean'].includes(column.logical_type))
  const dates = summary.columns.filter(detail => detail.temporal)
  return <div className="analytics-stack">
    <section><h2>Numerical statistics</h2>
      {numerical.length ? <>
        <p>Quartiles use linear interpolation. Sample variance and standard deviation use n − 1.</p>
        <Table caption="Numerical summary" className="analytics-summary-table analytics-numerical-table">
          {headers(['Column', 'Total', 'Valid', 'Missing', 'Incompatible', ...stats.map(([, label]) => label), 'Mode'])}
          <tbody>{numerical.map(({ column, numeric }) => numeric && <tr key={column.id}>
            <th scope="row">{column.name}</th><td>{number(summary.total_rows)}</td><td>{number(numeric.valid)}</td>
            <td>{number(column.missing)}</td><td>{number(numeric.invalid)}</td>
            {stats.map(([key]) => <td key={key}><ExactNumber value={numeric[key] as number | null} /></td>)}
            <td><Mode {...numeric} /></td>
          </tr>)}</tbody>
        </Table>
        {numerical.some(item => item.numeric?.note) && <details>
          <summary>Numerical coverage and precision notes</summary>
          <ul>{numerical.filter(item => item.numeric?.note).map(({ column, numeric }) => <li key={column.id}><strong>{column.name}</strong> {numeric?.note}</li>)}</ul>
        </details>}
      </> : <p>No numerical columns are available in this version.</p>}
    </section>
    <section><h2>Categorical summaries</h2>
      {categorical.length ? <>
        <p>Frequencies use exact stored categories. Percentages use present values in each column.</p>
        <Table caption="Categorical summary" className="analytics-summary-table">
          {headers(['Column', 'Distinct', 'Present', 'Missing', 'Most frequent values'])}
          <tbody>{categorical.map(({ column, top_values, remaining_distinct }) => <tr key={column.id}>
            <th scope="row">{column.name}</th><td>{number(column.distinct)}</td><td>{number(column.non_missing)}</td><td>{number(column.missing)}</td>
            <td>{top_values.length ? <details><summary><ValueLabel value={top_values[0].value} /> · {number(top_values[0].count)} ({percentage(top_values[0].percent)})</summary>
              <ul>{top_values.map(({ value, count, percent }, index) => <li key={index}><ValueLabel value={value} /> · {number(count)} (<ExactNumber value={percent} percent />)</li>)}</ul>
              {remaining_distinct > 0 && <p>{number(remaining_distinct)} more distinct values</p>}</details> : 'Unavailable'}</td>
          </tr>)}</tbody>
        </Table>
      </> : <p>No compatible categorical columns are available in this version.</p>}
    </section>
    <section><h2>Date and datetime summaries</h2>
      {dates.length ? <Table caption="Date and datetime summary" className="analytics-summary-table">
        {headers(['Column', 'Valid', 'Missing', 'Incompatible', 'Earliest', 'Latest', 'Coverage note'])}
        <tbody>{dates.map(({ column, temporal }) => temporal && <tr key={column.id}>
          <th scope="row">{column.name}</th><td>{number(temporal.valid)}</td><td>{number(column.missing)}</td><td>{number(temporal.invalid)}</td>
          <td>{temporal.earliest ?? 'Unavailable'}</td><td>{temporal.latest ?? 'Unavailable'}</td><td>{temporal.note ?? '—'}</td>
        </tr>)}</tbody>
      </Table> : <p>No date or datetime columns are available in this version.</p>}
    </section>
  </div>
}
