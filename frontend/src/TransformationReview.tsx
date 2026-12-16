import { useState } from 'react'
import type { Preview, Operations } from './api/transformations'
import type { DisplayValue } from './api/exploration'
import { ValueLabel } from './exploration/Inspector'
import { Button, Checkbox } from './ui/controls'
import { formatMagnitude } from './ui/numbers'
import { Table } from './ui/presentation'

export const evidenceLabels: Record<string, string> = {
  cell: 'Stored value', row_added: 'Row added', row_removed: 'Row removed',
  column_added: 'Column added', column_removed: 'Column removed',
  column_renamed: 'Column name', type: 'Logical type',
  row_order: 'Row position', column_order: 'Column position',
  duplicate_difference: 'Removed row → retained row', conversion_failure: 'Incompatible value',
}
const methodLabels: Record<string, string> = { iqr: 'IQR', zscore: 'Z-score', first: 'First occurrence', last: 'Last occurrence', any: 'Any selected column', all: 'All selected columns' }

function PrecisionValue({ exact }: { exact: string }) {
  const number = Number(exact)
  const nonzero = /[1-9]/.test(exact.split(/[eE]/)[0])
  const compact = Number.isFinite(number) && (number !== 0 || !nonzero) ? formatMagnitude(number) : exact
  return <>
    <span className="review-number">{compact}</span>
    {compact !== exact && <details className="review-precision">
      <summary>Exact value</summary><code>{exact}</code>
    </details>}
  </>
}

export function StoredValue({ value }: { value: DisplayValue }) {
  return (value.kind === 'integer' || value.kind === 'decimal') && value.text && !value.truncated
    ? <PrecisionValue exact={value.text} /> : <ValueLabel value={value} />
}

function Summary({ preview }: { preview: Preview }) {
  const { changes, parameters } = preview
  const restoreChanges: [string, unknown][] = [
    ['Rows added', changes.added_rows], ['Rows removed', changes.removed_rows],
    ['Columns added', changes.added_columns], ['Columns removed', changes.removed_columns],
    ['Columns renamed', changes.renamed_columns], ['Storage metadata changes', preview.summary?.['Storage metadata changes']],
  ]
  const rows = `${changes.before.rows} → ${changes.after.rows}`
  const entries: [string, unknown][] = preview.operation.id === 'rename_column'
    ? [['Renamed columns', changes.renamed_columns], ['Modified cells', changes.modified_cells]]
    : preview.operation.id === 'restore_original' ? [
      ['Rows', rows],
      ['Columns', `${changes.before.columns} → ${changes.after.columns}`],
      ['Stored cells changed', changes.modified_cells],
      ...restoreChanges.filter(([, value]) => typeof value === 'number' && value > 0),
    ] : Object.entries(preview.summary ?? {}).filter(([, value]) => !Array.isArray(value))
  if (preview.operation.id !== 'restore_original' && changes.before.rows !== changes.after.rows) entries.push(['Rows', rows])
  if (changes.changed_types) entries.push(['Logical type changes', changes.changed_types])
  return <dl className="transform-summary">
    {entries.map(([label, value]) => {
      const exact = String(value)
      const numericalReplacement = label === 'Replacement' &&
        (parameters.method === 'mean' || parameters.method === 'median' ||
          (parameters.replacement as { kind?: string } | undefined)?.kind === 'number')
      return <div key={label}><dt>{label}</dt><dd>{value === null ? 'Unavailable'
        : String(label).endsWith('bound') || numericalReplacement ? <PrecisionValue exact={exact} />
        : typeof value === 'number' ? formatMagnitude(value)
        : ['Method', 'Keep', 'Missing scope'].includes(String(label)) ? methodLabels[exact] ?? exact : exact}</dd></div>
    })}
    {(changes.row_order_changed || changes.column_order_changed) && <div><dt>Ordering</dt><dd>Changed</dd></div>}
  </dl>
}

type Tone = 'info' | 'warning' | 'error'
const tones: Record<Tone, string> = { info: 'Note', warning: 'Review', error: 'Blocked' }

function ReviewNotice({ tone, children }: { tone: Tone; children: string }) {
  return <p className="review-notice" data-tone={tone} role={tone === 'error' ? 'alert' : undefined}>
    <strong>{tones[tone]}</strong> {children}
  </p>
}

function PreviewNotices({ preview, blocked }: { preview: Preview; blocked: boolean }) {
  const { parameters, changes } = preview
  const operation = preview.operation.id
  const isConversion = operation === 'convert_type' || operation === 'parse_format_date'
  const notes = preview.warnings.filter(note => !blocked &&
    !note.startsWith('Applying this operation removes ') &&
    !(operation === 'remove_duplicates' && parameters.scope === 'full' && note.startsWith('Rows matching')))
  return <>
    {blocked && <ReviewNotice tone="error">Conversion rejected. The candidate is unchanged. Review the reasons below or choose a different format or failure policy.</ReviewNotice>}
    {!blocked && changes.removed_rows > 0 && !['treat_outliers', 'filter_rows'].includes(operation) &&
      <ReviewNotice tone="warning">Applying removes the affected rows and all their stored values from the active dataset.</ReviewNotice>}
    {!blocked && preview.has_changes && (operation === 'convert_placeholders' ||
      Number(preview.summary?.['Failures replaced with null'] ?? 0) > 0 ||
      (parameters.replacement as { kind?: string } | undefined)?.kind === 'null') &&
      <ReviewNotice tone="warning">Matched values will become explicit nulls.</ReviewNotice>}
    {!blocked && preview.has_changes && isConversion && (parameters.allow_time_loss || parameters.allow_identifier_loss) ?
      <ReviewNotice tone="warning">This configuration permits loss of leading zeros or time and offset information, depending on the selected conversion.</ReviewNotice> : null}
    {notes.map(note => {
      const risk = operation === 'treat_outliers' || (preview.has_changes && ['drop_columns', 'select_columns', 'filter_rows'].includes(operation)) || operation === 'clean_text' || operation === 'map_categories' ||
        (operation === 'remove_missing_rows' && changes.removed_rows > 0) ||
        (operation === 'remove_duplicates' && parameters.scope === 'selected' && note.startsWith('Rows matching')) ||
        (operation === 'fill_missing' && (parameters.method === 'mean' || parameters.method === 'median'))
      return <ReviewNotice key={note} tone={risk ? 'warning' : 'info'}>{note}</ReviewNotice>
    })}
    {changes.changed_types > 0 && <ReviewNotice tone="info">{isConversion
      ? 'Logical types reflect the converted representation and any values kept by the failure policy. Compare the previous and candidate types below.'
      : 'The logical type was reassessed after the stored values changed. Compare the previous and candidate types below.'}</ReviewNotice>}
  </>
}

function Scope({ preview, columns }: { preview: Preview; columns: Operations['columns'] }) {
  const { parameters, operation } = preview
  if (operation.id === 'rename_column') return null
  const ids = Array.isArray(parameters.column_ids) ? parameters.column_ids
    : parameters.column_id ? [parameters.column_id] : []
  const selected = ids.map(id => columns.find(column => column.id === id)?.name).filter(Boolean)
  const scope = selected.length > 3 ? `${selected.length} selected columns` : selected.length ? selected.join(', ') : 'Entire dataset'
  const subset = operation.id === 'treat_outliers'
    ? ` · ${parameters.scope === 'all' ? 'All flagged rows' : 'Only selected flagged rows'} · ${methodLabels[String(parameters.method)] ?? ''}`
    : operation.id === 'remove_duplicates' && parameters.scope === 'selected' ? ' · Match on selected columns' : ''
  return <p className="review-scope"><strong>Scope</strong> {scope}{subset}</p>
}

const structuralTables = [
  { title: 'Column layout', headers: ['Column', 'Type', 'Before', 'After'] },
  { title: 'Filter conditions', headers: ['Column', 'Operator', 'Value'] },
  { title: 'Sort keys', headers: ['Priority', 'Column', 'Direction', 'Missing values'] },
]

function StructuralTables({ preview }: { preview: Preview }) {
  return <>{structuralTables.map(({ title, headers }) => {
    const details = preview.summary?.[title]
    if (!Array.isArray(details)) return null
    return <Table key={title} caption={title}>
      <thead><tr>{headers.map(item => <th key={item} scope="col">{item}</th>)}</tr></thead>
      <tbody>{(details as Record<string, unknown>[]).map((item, index) => <tr key={index}>
        {headers.map((header, col) => {
          const value = item[header] === null ? (header === 'After' ? 'Removed' : '—')
            : item[header] === '' ? 'Empty text' : String(item[header])
          return col === 0 ? <th scope="row" key={header}>{value}</th> : <td key={header}>{value}</td>
        })}
      </tr>)}</tbody>
    </Table>
  })}</>
}

export function TransformationReview({ preview, busy, matches, expired, columns, apply, discard }: {
  preview: Preview; busy: boolean; matches: boolean; expired: boolean; columns: Operations['columns']
  apply: (approveRedoDiscard: boolean) => void; discard: () => void
}) {
  const [approvedPreview, setApprovedPreview] = useState<string>()
  const redoCount = preview.redo_versions ?? 0
  const approved = approvedPreview === preview.preview_id
  const blocked = !preview.has_changes && preview.parameters.failures === 'reject' &&
    Number(preview.summary?.['Failed conversions'] ?? 0) > 0
  const name = (id: string) => columns.find(column => column.id === id)?.name ?? 'Column'
  return <>
    <h3>{preview.operation.name}</h3>
    <p>Review changes from {preview.base_version.number}. The original dataset is preserved.</p>
    <Scope preview={preview} columns={columns} />
    <p>Expires {new Date(preview.expires_at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}.</p>
    <PreviewNotices preview={preview} blocked={blocked} />
    {!!preview.impact?.length && <details className="impact-panel"><summary>Statistical impact <span>({preview.impact.length} {preview.impact.length === 1 ? 'measure' : 'measures'})</span></summary>
      {preview.operation.id === 'fill_missing' && preview.impact.some(row => row.metric.endsWith('sample variance') && row.before != null && row.after != null && row.after < row.before) &&
        <p role="note">Imputation reduced sample variance. Review the spread before applying.</p>}
      <p>Up to three shared columns, prioritizing targets. Counts use shared bins or labels. Pearson uses complete pairs.</p>
      <Table caption="Measured candidate changes"><thead><tr><th>Measure</th><th>Before</th><th>Candidate</th></tr></thead>
        <tbody>{preview.impact.map((row, i) => <tr key={i}><th scope="row">{row.metric}</th>
          <td>{formatMagnitude(row.before)}</td><td>{formatMagnitude(row.after)}</td></tr>)}</tbody></Table></details>}
    {redoCount > 0 && preview.has_changes && <ReviewNotice tone="warning">
      {`Applying discards ${redoCount} redoable ${redoCount === 1 ? 'version' : 'versions'}. Approval is required below.`}
    </ReviewNotice>}
    {!blocked && !preview.has_changes && <p role="status">No changes to apply. Update the configuration to review a different candidate.</p>}
    {!matches && <ReviewNotice tone="warning">The configuration changed. Generate a new preview before applying.</ReviewNotice>}
    {expired && <ReviewNotice tone="error">This preview expired. Generate a fresh preview.</ReviewNotice>}
    <div className="review-action-bar" role="group" aria-label="Preview actions">
      {redoCount > 0 && preview.has_changes && <Checkbox
        label={`Discard ${redoCount} redoable ${redoCount === 1 ? 'version' : 'versions'} when applying`}
        checked={approved} disabled={busy || !matches || expired}
        onChange={event => setApprovedPreview(event.target.checked ? preview.preview_id : undefined)} />}
      <div className="transform-actions">
        <Button disabled={busy || !matches || expired || !preview.has_changes || (redoCount > 0 && !approved)} onClick={() => apply(redoCount > 0 && approved)}>Apply operation</Button>
        <Button variant="outline" disabled={busy || expired} onClick={discard}>Discard preview</Button>
      </div>
    </div>
    <Summary preview={preview} />
    {preview.operation.id === 'derive_column' && !!preview.parameters.fitted && Object.keys(preview.parameters.fitted).length > 0 &&
      <details><summary>Fitted values and category order</summary>
        <p>One-hot suffixes start at 1. Ordinal codes start at 0. Bin upper edges are inclusive.</p>
        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{JSON.stringify(preview.parameters.fitted, null, 2)}</pre>
      </details>}
    <StructuralTables preview={preview} />
    {Array.isArray(preview.summary?.Mappings) && <Table caption="Category mappings">
      <thead><tr><th>Source</th><th>Canonical label</th><th>Affected</th></tr></thead>
      <tbody>{(preview.summary.Mappings as { Source: string; Target: string; Affected: number }[]).map(item =>
        <tr key={item.Source}><td>{item.Source}</td><td>{item.Target}</td><td>{item.Affected}</td></tr>)}</tbody>
    </Table>}
    {preview.examples.length > 0 && <Table className="review-evidence-table" caption={blocked ? 'Rejected values' : 'Before and after'}>
      <thead><tr><th scope="col">{blocked ? 'Failure' : 'Change'}</th><th scope="col">Current version</th><th scope="col">Candidate</th></tr></thead>
      <tbody>{preview.examples.map((example, index) => {
        const removed = example.kind === 'row_removed'
        const unchanged = blocked || (example.kind === 'conversion_failure' && preview.parameters.failures !== 'null')
        return <tr key={index}>
          <th scope="row">{evidenceLabels[example.kind] ?? example.kind}{example.column_id && preview.operation.id !== 'rename_column' ? ` · ${name(example.column_id)}` : ''}{example.position ? ` · Row ${example.position}` : ''}</th>
          <td>
            {example.before ? <StoredValue value={example.before} /> : '—'}
            {example.reason && <p className="review-evidence-note">{example.reason}</p>}
            {example.context && <p className="review-evidence-note">{name(example.context.column_id)} · <ValueLabel value={example.context.value} /></p>}
            {example.row_id && <details className="review-precision"><summary>Technical row reference</summary><code>{example.row_id}</code></details>}
          </td>
          <td className={!unchanged && !removed && example.after && example.kind !== 'duplicate_difference' ? 'transform-candidate-value' : undefined}>
            {unchanged ? 'Unchanged' : removed ? 'Removed' : example.after ? <StoredValue value={example.after} /> : '—'}
          </td>
        </tr>
      })}</tbody>
    </Table>}
  </>
}
