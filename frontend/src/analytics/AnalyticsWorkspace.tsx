import { useState } from 'react'
import type { Insights, Summary } from '../api/analytics'
import type { Dataset } from '../api/imports'
import { Button, Tab, TabList, TabPanel, Tabs } from '../ui/controls'
import { Robust, Sensitivity, Missingness } from './Decision'
import { Distributions } from './Distributions'
import { Relationships } from './Relationships'
import { ExactNumber, Result, number, useAnalytics } from './shared'
import type { Context } from './shared'
import { Statistics } from './Statistics'
import { TimeSeries } from './TimeSeries'

const tabs = [['statistics', 'Statistics'], ['distributions', 'Distributions'], ['relationships', 'Relationships'],
  ['time-series', 'Time series'], ['missingness', 'Missingness'], ['sensitivity', 'Sensitivity'], ['insights', 'Insights']] as const

const rules: Record<string, { category: string; metric: string; view: string }> = {
  shared_gaps: { category: 'Missingness', metric: 'Shared gaps', view: 'missingness' },
  sensitive: { category: 'Sensitivity', metric: 'Pearson r', view: 'sensitivity' },
  center_gap: { category: 'Distribution', metric: 'Mean', view: 'distributions' },
  analytical_coverage: { category: 'Coverage', metric: 'Missing', view: 'missingness' },
  dominant_category: { category: 'Categories', metric: 'Share (%)', view: 'distributions' },
  constant_numeric: { category: 'Variation', metric: 'Value', view: 'statistics' },
  iqr_extremes: { category: 'Distribution', metric: 'Flagged', view: 'distributions' },
  quartile_asymmetry: { category: 'Distribution', metric: 'Quartile skewness', view: 'distributions' },
  small_sample: { category: 'Sample size', metric: 'Valid observations', view: 'statistics' },
  strong_pearson: { category: 'Relationship', metric: 'Pearson r', view: 'relationships' },
  small_pair_sample: { category: 'Sample size', metric: 'Complete pairs', view: 'relationships' },
}

function InsightCard({ item, total, navigate, version }: { version: string;
  item: Insights['items'][number]; total: number; navigate: (tab: string, ids: string[]) => void
}) {
  const rule = rules[item.rule]
  const primary = item.rule === 'analytical_coverage' && !item.evidence.Missing ? 'Incompatible' : rule?.metric
  const value = primary ? item.evidence[primary] : undefined
  const evidence = Object.entries(item.evidence).filter(([label]) => label !== primary)
  const view = rule?.view ?? 'statistics'
  const pairCount = item.evidence['Complete pairs']
  return <li className="analytics-panel">
    <header className="analytics-insight-heading">
      <p className="eyebrow">{rule?.category ?? 'Observation'}</p>
      <h3>{item.observation}</h3>
      {typeof value === 'number' && <div className="analytics-insight-metric">
        <div className="analytics-insight-value"><ExactNumber value={value} percent={primary === 'Share (%)'} /></div>
        <span>{primary === 'Share (%)' ? 'Share of present values' : primary}</span>
      </div>}
      <p className="analytics-insight-variables">{item.columns.map(column => column.name).join(' · ')}</p>
    </header>
    <dl>{evidence.map(([label, value]) => <div key={label}><dt>{label}</dt>
      <dd>{typeof value === 'number' ? <ExactNumber value={value} percent={label.endsWith('(%)')} /> : value}</dd></div>)}
      {typeof pairCount === 'number' && <div><dt>Dataset rows</dt><dd>{number(total)}</dd></div>}
    </dl>
    <p className="analytics-coverage">{item.limitation}</p>
    {item.columns[0] && ['sensitive', 'iqr_extremes', 'shared_gaps'].includes(item.rule) && <a href={'/workspace/clean?' + new URLSearchParams({
      operation: item.rule === 'shared_gaps' ? 'set_missing_policy' : 'treat_outliers', column: item.columns.at(-1)!.id,
      version,
    })}>Review in Clean</a>}
    <Button variant="quiet" onClick={() => navigate(view, item.columns.map(c => c.id))}>Open {tabs.find(([key]) => key === view)?.[1]}</Button>
  </li>
}

function Findings({ context, total, navigate }: { context: Context; total: number; navigate: (tab: string, ids: string[]) => void }) {
  const result = useAnalytics<Insights>(context, 'insights')
  const data = result.data
  return <Result {...result}>{data && <>
    <p>Advisory observations based on stored data. Review the evidence and coverage before drawing conclusions.</p>
    {data.correlation_columns < data.numerical_columns && <p>Relationship rules evaluate the first {data.correlation_columns} of {data.numerical_columns} numerical columns in dataset order.</p>}
    {data.items.length === 0 ? <p>No insight rules matched the eligible observations in this version.</p>
      : <ul className="analytics-findings">{data.items.map((item, index) => <InsightCard version={context.version} key={index} item={item} total={total} navigate={navigate} />)}</ul>}
    {data.omitted_insights > 0 && <p>{number(data.omitted_insights)} further matching observations are omitted.</p>}
  </>}</Result>
}

export default function AnalyticsWorkspace({ dataset, refresh }: { dataset: Dataset; refresh: () => void }) {
  const [pair, setPair] = useState<string[]>([])
  const [tab, setTab] = useState('statistics')
  const context: Context = { id: dataset.id, version: dataset.active_version.id, refresh }
  const summary = useAnalytics<Summary>(context, 'summary')
  const data = summary.data
  const numerical = data?.columns.filter(item => item.numeric).map(item => item.column) ?? []
  const categorical = data?.columns.map(item => item.column).filter(column => ['categorical', 'text', 'boolean'].includes(column.logical_type)) ?? []
  const dates = data?.columns.filter(item => item.temporal).map(item => item.column) ?? []
  return <section className="analytics-workspace" aria-label="Dataset analytics">
    <p className="analytics-version">{dataset.filename} · {dataset.active_version.number} active</p>
    <Tabs value={tab} onValueChange={setTab}>
      <TabList aria-label="Analytics views" className="analytics-tabs">{tabs.map(([id, label]) => <Tab key={id} value={id}>{label}</Tab>)}</TabList>
      <Result {...summary}>{data && <div className="analytics-content" key={context.version}>
        {data.total_rows === 0 ? tabs.map(([value]) => <TabPanel key={value} value={value}>
          <p>This version has no rows. Statistics and charts are unavailable.</p>
          {!!data.columns.length && <details className="analytics-schema"><summary>Column schema ({number(data.columns.length)})</summary>
            <ul>{data.columns.map(({ column }) => <li key={column.id}>{column.name} · {column.logical_type}</li>)}</ul>
          </details>}
        </TabPanel>) : <>
        <TabPanel value="statistics"><Statistics summary={data} />
          {!!numerical.length && <Robust context={context} numerical={numerical} />}</TabPanel>
        <TabPanel value="distributions"><Distributions context={context} numerical={numerical} categorical={categorical}
          maxBins={data.limits.bins} maxCategories={data.limits.categories} /></TabPanel>
        <TabPanel value="relationships"><Relationships context={context} numerical={numerical} categorical={categorical}
          maxPoints={data.limits.scatter_points} maxColumns={data.limits.matrix_columns} /></TabPanel>
        <TabPanel value="time-series"><TimeSeries context={context} dates={dates} numerical={numerical} /></TabPanel>
        <TabPanel value="missingness">{!!data.columns.length && <Missingness initial={data.columns.find(c => c.column.id === pair[0])?.column.id} context={context} columns={data.columns.map(c => c.column)} numerical={numerical} />}</TabPanel>
        <TabPanel value="sensitivity">{numerical.length >= 2 ? <Sensitivity context={context} numerical={numerical} initial={pair.filter(id => numerical.some(c => c.id === id))} /> : <p>Choose a dataset with two numerical columns.</p>}</TabPanel>
        <TabPanel value="insights"><Findings context={context} total={data.total_rows} navigate={(view, ids) => { setPair(ids); setTab(view) }} /></TabPanel>
        </>}
      </div>}</Result>
    </Tabs>
  </section>
}
