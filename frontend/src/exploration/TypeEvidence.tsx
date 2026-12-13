import type { Column } from '../api/imports'

export function TypeEvidence({ column }: { column: Column }) {
  const evidence = column.type_evidence
  if (!evidence) return null
  const formats = { iso: 'Year–month–day', dmy: 'Day–month–year', mdy: 'Month–day–year' }
  return <details className="type-evidence">
    <summary>Suggested {evidence.dominant_type} · {evidence.role}</summary>
    <div>{evidence.parse_success_rate === null ? 'No present observations' :
      Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 }).format(evidence.parse_success_rate) + ' parse coverage'}</div>
    <div>{evidence.valid} valid · {evidence.missing} null or absent · {evidence.incompatible} incompatible · {evidence.ambiguous} need confirmation</div>
    {!!evidence.suggested_formats.length && <div>Candidate formats {evidence.suggested_formats.map(format => formats[format as keyof typeof formats] ?? format).join(', ')}</div>}
    {!!evidence.suggested_locales.length && <div>Candidate locales {evidence.suggested_locales.join(', ')}</div>}
    {!!evidence.currency_symbols.length && <div>Currency symbols {evidence.currency_symbols.join(' ')}</div>}
    {!!evidence.exceptions.length && <div>Examples {evidence.exceptions.map((value, index) => <code key={index}>{JSON.stringify(value)}{' '}</code>)}</div>}
  </details>
}
