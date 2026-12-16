import { Link } from 'react-router-dom'
import { formatMagnitude } from '../ui/numbers'
import type { ReactNode } from 'react'

type Feature={name:string;type:string;role:string;missing:number;distinct:number;mode:number;present:number;by_group:number[]}
export type Readiness={
  rows:number;usable:number;target:string;target_missing:number;quality_findings:number
  distribution:{label:string;count:number}[];median:number|null;group_count:number
  features:Feature[];duplicate_excess:number;conflicting_patterns:number
  findings:{priority:number;title:string;evidence:string;action:string}[];splits:string[]
  vif:{values?:{feature:string;vif:number}[];reason?:string;complete?:number}
  correlations:{left:string;right:string;r:number;pairs:number}[]
}
type Sample={name:string;type:string;role:string;physical:number;policy:number;used:number;excluded:number;
  mean?:number;median?:number;minimum?:number;maximum?:number;sample_standard_deviation?:number;distinct?:number;note?:string}
type Pair={left:Sample;right:Sample;reason?:string;ks?:number;wasserstein?:number;js?:number
  bins?:{lo:number;hi:number;left:number;right:number}[]
  frequencies?:{category:string;left:number;right:number}[]
  new_count?:number;removed_count?:number;new?:string[];removed?:string[]}
export type Comparison={left:{rows:number;columns:number};right:{rows:number;columns:number};added:string[];removed:string[];
  alignment?:{added:number;removed:number;modified:number;unchanged:number};columns:Pair[]}

function fmt(x?:number|null) {
  return x==null?'—':formatMagnitude(x)
}
function Evidence({title,heads,rows}:{title:string;heads:string[];rows:ReactNode[][]}) {
  return <div className="study-table" role="region" aria-label={title} tabIndex={0}>
    <table aria-label={title}>
      <thead><tr>{heads.map((h,i)=><th scope="col" key={i}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((r,i)=><tr key={i}>{r.map((c,j)=><td key={j}>{c}</td>)}</tr>)}</tbody>
    </table>
  </div>
}
function Bar({count,total,second=false}:{count:number;total:number;second?:boolean}) {
  if (!total) return <span>No eligible values</span>
  return <div className="study-bar"><span>{count.toLocaleString()} · {(100*count/total).toFixed(1)}%</span>
    <div><i className={second?'second':''} style={{width:100*count/total+'%'}}/></div></div>
}

export function ReadinessReport({data:d}:{data:Readiness}) {
  return <>
    <section className="study-card">
      <h2>{d.target} · {d.usable.toLocaleString()} of {d.rows.toLocaleString()} usable outcomes</h2>
      <p>{d.target_missing} {d.target_missing === 1 ? 'missing label' : 'missing labels'} · {d.duplicate_excess} {d.duplicate_excess === 1 ? 'excess duplicate observation' : 'excess duplicate observations'} · {d.conflicting_patterns} {d.conflicting_patterns === 1 ? 'conflicting pattern' : 'conflicting patterns'} · <Link to="/workspace/data-quality">{d.quality_findings} {d.quality_findings === 1 ? 'dataset quality finding' : 'dataset quality findings'}</Link></p>
      <p>These checks flag questions for investigation. They cannot establish leakage or predict model performance.</p>
      <Evidence title="Prioritized findings" heads={['Review','Evidence','Suggested action']} rows={d.findings.map(f=>[
        <><small className={'priority-'+f.priority}>{['','Check first','Investigate','Preparation'][f.priority]}</small>{f.title}</>,f.evidence,f.action])}/>
      {!d.findings.length && <p>No screening rules triggered for this configuration.</p>}
    </section>
    <section className="study-card">
      <h2>Validation strategy</h2>
      {d.splits.map((s,i)=><p key={i}>{s}</p>)}
      <p>Split first. Fit imputers, encoders and scalers on training rows only, then reuse those parameters on held-out rows. Learning from held-out values can inflate evaluation results.</p>
      <div className="study-links">
        <Link to="/workspace/clean">Clean missing values</Link>
        <Link to="/workspace/transform">Select or derive features</Link>
        <Link to="/workspace/analytics">Explore correlations and outliers</Link>
      </div>
    </section>
    <section className="study-card">
      <h2>{d.median==null?'Class distribution':'Target groups · median '+fmt(d.median)}</h2>
      {d.group_count>20 && <p>Showing the 20 largest of {d.group_count} groups. Statistics include all groups.</p>}
      <Evidence title="Target distribution" heads={['Group','Count and share of usable labels']}
        rows={d.distribution.map(g=>[g.label,<Bar count={g.count} total={d.usable}/>])}/>
      <h3>Feature evidence</h3>
      <p>Overall counts cover every row. The final columns show missing counts for each usable target group.</p>
      <Evidence title="Missingness by target" heads={['Feature','Role','Missing','Distinct','Mode count',...d.distribution.map(g=>g.label)]}
        rows={d.features.map(f=>[f.name,f.role,f.missing,f.distinct,f.mode+' / '+f.present,...f.by_group])}/>
    </section>
    <section className="study-card">
      <h2>Linear relationships</h2>
      {d.correlations.length?<Evidence title="Correlated features" heads={['First feature','Second feature','Pearson r','Complete pairs']}
        rows={d.correlations.map(c=>[c.left,c.right,fmt(c.r),c.pairs])}/>:<p>No numeric feature pair met the screening rule of |r| ≥ 0.90 on at least three complete pairs.</p>}
      <h3>Variance inflation factors {d.vif.complete!=null && '· '+d.vif.complete+' complete rows'}</h3>
      {d.vif.values ? <Evidence title="Variance inflation" heads={['Predictor','VIF']} rows={d.vif.values.map(v=>[v.feature,fmt(v.vif)])}/> : <p>{d.vif.reason}</p>}
      <details><summary>Screening methods and limitations</summary>
        <p>VIF uses the inverse Pearson correlation matrix on complete numeric features. Singular or unstable matrices are excluded. VIF ≥ 5 and large correlations are prompts for review, not universal rules.</p>
        <p>Class ratios of at least 3 to 1, a 95% modal share, or at least 20 categories covering half the observed count trigger checks. IQR fences require four finite values and positive IQR. Duplicate patterns use exact typed predictors after masking policy gaps.</p>
      </details>
    </section>
  </>
}

function Distribution({pair:p}:{pair:Pair}) {
  const a=p.left,b=p.right
  const series=p.bins?.map((v,i)=>({category:'['+String(v.lo)+', '+String(v.hi)+(i===p.bins!.length-1?']':')'),left:v.left,right:v.right})) ?? p.frequencies
  return <details className="study-card">
    <summary>{a.name} → {b.name} · {p.ks!=null?'KS '+fmt(p.ks)+' · Wasserstein '+fmt(p.wasserstein):p.js!=null?'Jensen–Shannon '+fmt(p.js)+' bits':'Review eligibility'}</summary>
    {p.reason && <p>{p.reason}</p>}
    <Evidence title={'Summary for '+a.name} heads={['Input','Used','Excluded','Mean','Median','Min','Max','Sample SD','Distinct']}
      rows={[a,b].map((s,i)=>[i?'Comparison':'Baseline',s.used,s.excluded,fmt(s.mean),fmt(s.median),fmt(s.minimum),fmt(s.maximum),fmt(s.sample_standard_deviation),fmt(s.distinct)])}/>
    {[a.note,b.note].map((t,i)=>t && <p key={i}>{i?'Comparison':'Baseline'} · {t}</p>)}
    {p.bins && <p>Intervals include the lower bound. Only the last includes its upper bound. Shares use eligible values in each dataset.</p>}
    {series && <Evidence title={'Distribution of '+a.name} heads={[p.bins?'Shared interval':'Category · top 20 combined','Baseline','Comparison']}
      rows={series.map(v=>[v.category,<Bar count={v.left} total={a.used}/>,<Bar count={v.right} total={b.used} second/>])}/>}
    {p.frequencies && <><p>New categories ({p.new_count}) · {p.new?.join(', ')||'None'}</p>
      <p>Removed categories ({p.removed_count}) · {p.removed?.join(', ')||'None'}</p><p>Up to 20 examples per list. Long labels are shortened.</p></>}
  </details>
}

export function ComparisonReport({data:d}:{data:Comparison}) {
  const k=d.alignment
  const delta=(x:number,y:number)=>x.toLocaleString()+' → '+y.toLocaleString()+' ('+(y>=x?'+':'')+(y-x).toLocaleString()+')'
  return <>
    <section className="study-card">
      <h2>Rows {delta(d.left.rows,d.right.rows)} · Columns {delta(d.left.columns,d.right.columns)}</h2>
      <p>Added columns · {d.added.join(', ')||'None'}<br/>Removed columns · {d.removed.join(', ')||'None'}</p>
      {k?<p>Aligned observations · {k.added} added · {k.removed} removed · {k.modified} modified · {k.unchanged} unchanged. Modifications compare mapped stored values only.</p>
        :<p>Without alignment keys, individual row changes are unknown.</p>}
      <p>Each measure runs from baseline to comparison. Policy counts exclude physical gaps.</p>
      {d.columns.length?<Evidence title="Schema and missingness" heads={['Mapping','Logical type','Role','Physical missing','Policy missing','Eligible','Excluded']}
        rows={d.columns.map(({left:a,right:b})=>[a.name+' → '+b.name,a.type===b.type?a.type:<strong>{a.type} → {b.type}</strong>,
          a.role===b.role?a.role:<strong>{a.role} → {b.role}</strong>,delta(a.physical,b.physical),delta(a.policy,b.policy),delta(a.used,b.used),delta(a.excluded,b.excluded)])}/>
        :<p>No columns mapped. Map at least one pair for distribution checks.</p>}
    </section>
    <h2>Distributions</h2>
    <p>Observed differences do not establish statistical significance, causation or model degradation.</p>
    <details className="study-card"><summary>How to interpret distances</summary>
      <p>Both samples need eligible values. Each measure excludes nulls, absent fields, policy gaps and nonfinite values independently. Numeric values use binary64, which may merge close values. Out-of-range numbers are excluded.</p>
      <p>KS is the largest absolute empirical CDF gap (0–1). Wasserstein integrates that gap in the original units. Check units before comparing. Bins share the pooled range and include the last upper edge.</p>
      <p>Jensen–Shannon divergence uses base 2 and each sample’s normalized frequencies over the union of typed categories. It ranges from 0 to 1 bit. Unseen levels have zero mass. All observations contribute independently of key alignment.</p>
    </details>
    {d.columns.map((p,i)=><Distribution pair={p} key={i}/>)}
  </>
}
