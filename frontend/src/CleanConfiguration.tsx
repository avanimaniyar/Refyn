import { useCallback, useId, useState } from 'react'
import type { MissingPolicy } from './api/imports'
import { TypeEvidence } from './exploration/TypeEvidence'
import { SuggestionsPanel } from './QualityTools'
import type { ExplorerColumn } from './api/exploration'
import { inspectValues } from './api/transformations'
import type { InspectionKind, Parameters, Target } from './api/transformations'
import { ValueLabel } from './exploration/Inspector'
import { useResource } from './exploration/resources'
import { Button, Checkbox, Input, Radio, Select } from './ui/controls'
import { ErrorState, LoadingState } from './ui/presentation'

type Entry = [string, string]
type FieldProps = { label: string; value: string; options: Entry[]; set: (value: string) => void }
type TypedValue = { kind: string; value: string }
type Mapping = { source_row_id?: string; source_text?: string; target: TypedValue }
const representations: Entry[] = [['text', 'Text'], ['number', 'Number'], ['boolean', 'Boolean'], ['null', 'Explicit null']]
const failures: Entry[] = [['reject', 'Reject if any value fails'], ['preserve', 'Preserve failed values'], ['null', 'Replace failed values with null']]
const normalTypes: Entry[] = [['integer', 'Integer'], ['decimal', 'Decimal'], ['text', 'Text'], ['boolean', 'Boolean'], ['date', 'Date'], ['datetime', 'Datetime']]
export const defaultMissingPolicy: MissingPolicy = { empty: false, whitespace: false, tokens: [] }
const dateFormats: Entry[] = [['iso', 'ISO'], ['dmy', 'DD/MM/YYYY'], ['mdy', 'MM/DD/YYYY']]
const missingHelp: Record<string, string> = {
  mean: 'Uses the arithmetic average of compatible present numbers. Extreme values can pull it toward them.',
  median: 'Uses the middle of the ordered compatible numbers. It is less sensitive to extreme values.',
  mode: 'Uses the most frequent stored value. Inspect the choices if several tie.',
  custom: 'Uses the representation and value you specify for the missing cells.',
  forward: 'Uses the nearest earlier present value in committed row order. Leading gaps remain.',
  backward: 'Uses the nearest later present value in committed row order. Trailing gaps remain.',
}
const outlierHelp: Record<string, string> = {
  remove: 'Removes each selected row and all its values, including values in other columns.',
  cap: 'Uses the nearest applicable calculated bound and keeps each selected row.',
  replace: 'Uses your numerical replacement for selected flags and keeps each row.',
}
const failureHelp: Record<string, string> = {
  reject: 'Any incompatible value blocks the entire conversion. The candidate stays unchanged.',
  preserve: 'Converts compatible values and keeps incompatible ones in their original representation. The column can remain mixed.',
  null: 'Converts compatible values and replaces incompatible ones with explicit nulls. Review the affected values before applying.',
}

export function cleanConfigurationError(operation: string, params: Parameters, columns: ExplorerColumn[]): string | undefined {
  const multiColumn = operation === 'remove_missing_rows' || operation === 'remove_duplicates'
  if (!multiColumn && !columns.some(column => column.id === params.column_id)) return 'Choose a target column.'
  if (operation === 'remove_missing_rows' || (operation === 'remove_duplicates' && params.scope === 'selected')) {
    if (!(params.column_ids as string[] | undefined)?.length) return 'Select at least one scope column.'
  }
  if (operation === 'treat_outliers' && params.scope === 'selected' && !(params.row_ids as string[] | undefined)?.length) {
    return 'Select at least one flagged observation.'
  }
  if (operation === 'set_missing_policy') {
    const policy = params.policy as MissingPolicy | undefined
    if (!policy) return 'Choose a target column.'
    if (policy.tokens.length > 20 || policy.tokens.some(token => token.length > 128 || !token.trim()) ||
        new Set(policy.tokens).size !== policy.tokens.length) return 'Enter up to 20 distinct nonblank tokens, up to 128 characters each.'
  }
  const required: Record<string, string[]> = {
    fill_missing: ['method'], remove_missing_rows: ['match'], convert_placeholders: ['match'],
    remove_duplicates: ['scope', 'keep'], treat_outliers: ['method', 'scope', 'treatment'],
    clean_text: ['method'], find_replace: ['method'], convert_type: ['target'], parse_format_date: ['method', 'format'],
  }
  if (required[operation]?.some(key => !params[key])) return 'Complete the operation options.'
  if (operation === 'convert_type' && ['integer', 'decimal'].includes(String(params.target)) && !params.numeric_locale) {
    return 'Choose a numeric locale to confirm the decimal and grouping separators.'
  }
  if (operation === 'convert_placeholders' && params.match === 'literal' && !params.value) return 'Enter the literal text to match.'
  if (operation === 'map_categories') {
    const mappings = params.mappings as Mapping[] | undefined
    if (!mappings?.length || mappings.some(item => !item.target.value)) return 'Enter a canonical label for every selected mapping.'
  }
  const ready = (field: string) => {
    const value = params[field] as TypedValue | undefined
    return !!value?.kind && (value.kind !== 'number' && value.kind !== 'boolean' || !!value.value.trim())
  }
  if ((operation === 'fill_missing' && params.method === 'custom') ||
      (operation === 'treat_outliers' && params.treatment === 'replace') || operation === 'find_replace') {
    if (!ready('replacement')) return 'Complete the replacement value.'
  }
  if (operation === 'find_replace' && (!ready('source') ||
      (params.method === 'substring' && !(params.source as TypedValue).value))) return 'Complete the search value.'
}

function Choice({ label, value, options, set }: FieldProps) {
  return <Select label={label} value={value} onChange={event => set(event.target.value)}>
    <option value="">Choose {label.toLowerCase()}</option>
    {options.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
  </Select>
}

function ValueField({ label, current, set, allowed }: {
  label: string; current?: TypedValue; set: (value: TypedValue) => void; allowed?: string[]
}) {
  const kind = current?.kind ?? ''
  return <div className="clean-fields">
    <Choice label={`${label} representation`} value={kind}
      options={allowed ? representations.filter(([key]) => allowed.includes(key)) : representations}
      set={value => set({ kind: value, value: '' })} />
    {kind === 'boolean' ? <Choice label={label} value={current?.value ?? ''} options={ [['true', 'True'], ['false', 'False']] }
      set={value => set({ kind, value })} /> : kind && kind !== 'null' ? <Input label={label} maxLength={4096}
      value={current?.value ?? ''} onChange={event => set({ kind, value: event.target.value })} /> : null}
  </div>
}

export function InspectionOptions({ dataset, column, kind, params, patch, refresh }: {
  dataset: Target; column: string; kind: InspectionKind; params: Parameters
  patch: (value: Parameters) => void; refresh: () => void
}) {
  const [page, setPage] = useState(1)
  const { dataset_id, version_id } = dataset
  const load = useCallback((signal: AbortSignal) => inspectValues({ dataset_id, version_id }, column, kind, page, signal),
    [dataset_id, version_id, column, kind, page])
  const result = useResource(load, refresh)
  if (result.loading) return <div role="status"><LoadingState>Loading matching values…</LoadingState></div>
  if (result.error) return <div className="clean-fields"><ErrorState>{result.error.message}</ErrorState>
    <Button variant="outline" onClick={result.retry}>Retry values</Button></div>
  const data = result.data
  if (!data) return null
  const mappings = (params.mappings ?? []) as Mapping[]
  const rows = (params.row_ids ?? []) as string[]
  return <div className="clean-options">
    <p>{data.total} {kind === 'mode' ? 'most frequent values' : kind === 'categories' ? 'stored text labels' : 'flagged rows'}</p>
    {data.note && <p>{data.note}</p>}
    {data.values.map(item => {
      const reference = kind === 'iqr' || kind === 'zscore' ? `Row ${item.position}` : `${item.count} occurrences`
      const label = `${reference} · ${item.value.text ?? item.value.kind}`
      if (kind === 'categories') {
        const matches = (entry: Mapping) => entry.source_row_id === item.row_id ||
          (item.source_text != null && entry.source_text === item.source_text)
        const index = mappings.findIndex(matches)
        const mapping = mappings[index]
        const update = (entry?: Mapping) => patch({
          mappings: [...mappings.filter(existing => !matches(existing)), ...(entry ? [entry] : [])],
        })
        return <div className="clean-choice-row" key={item.row_id}>
          <span><ValueLabel value={item.value} /> · {reference}</span>
          {mapping ? <>
            <Input label={`Canonical label for ${item.value.text ?? item.value.kind}`} value={mapping.target.value}
              maxLength={4096} onChange={event => update({ ...mapping, target: { kind: 'text', value: event.target.value } })} />
            <Button variant="quiet" onClick={() => update()}>Remove mapping</Button>
          </> : <Button variant="outline" disabled={mappings.length >= 100}
            onClick={() => update({ ...(item.source_text == null ? { source_row_id: item.row_id } : { source_text: item.source_text }), target: { kind: 'text', value: '' } })}>Map this label</Button>}
        </div>
      }
      if (kind === 'mode') return <Radio name="mode" key={item.row_id} label={label}
        checked={params.mode_row_id === item.row_id || (item.selector != null && params.mode_value === item.selector)}
        onChange={() => patch({ mode_row_id: item.selector == null ? item.row_id : undefined, mode_value: item.selector ?? undefined })} />
      if (params.scope !== 'selected') return <div key={item.row_id}>{reference} · <ValueLabel value={item.value} /></div>
      const chosen = rows.includes(item.row_id)
      return <Checkbox key={item.row_id} label={label} disabled={!chosen && rows.length >= 250} checked={chosen}
        onChange={() => patch({ row_ids: chosen ? rows.filter(id => id !== item.row_id) : [...rows, item.row_id] })} />
    })}
    {data.total > 25 && <div className="transform-actions">
      <Button variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous values</Button>
      <Button variant="outline" disabled={page * 25 >= data.total} onClick={() => setPage(page + 1)}>Next values</Button>
    </div>}
  </div>
}

export function CleanConfiguration({ operation, columns, params, change, dataset, refresh, disabled }: {
  operation: string; columns: ExplorerColumn[]; params: Parameters; change: (params: Parameters) => void
  dataset: Target; refresh: () => void; disabled: boolean
}) {
  const [inspectionOpen, setInspectionOpen] = useState(false)
  const roundingHelp = useId()
  const column = String(params.column_id ?? '')
  const selected = columns.find(item => item.id === column)
  const logical = selected?.logical_type
  const numerical = logical === 'integer' || logical === 'decimal'
  const method = String(params.method ?? '')
  const scope = String(params.scope ?? '')
  const patch = (value: Parameters) => change({ ...params, ...value })
  const pick = (label: string, field: string, entries: Entry[], set?: (value: string) => void) =>
    <Choice label={label} options={entries} value={String(params[field] ?? '')} set={set ?? (value => patch({ [field]: value }))} />
  const bool = (label: string, field: string, initial = false) =>
    <Checkbox label={label} checked={Boolean(params[field] ?? initial)} onChange={event => patch({ [field]: event.target.checked })} />
  const value = (label: string, field: string, allowed?: string[]) =>
    <ValueField label={label} current={params[field] as TypedValue | undefined} allowed={allowed} set={value => patch({ [field]: value })} />
  const selectedColumns = (params.column_ids ?? []) as string[]
  const multi = operation === 'remove_missing_rows' || operation === 'remove_duplicates'
  const outlier = operation === 'treat_outliers'
  const inspection = outlier && (method === 'iqr' || method === 'zscore') ? method
    : operation === 'map_categories' ? 'categories' : operation === 'fill_missing' && method === 'mode' ? 'mode' : undefined
  const clearOnChange = (next: string) => {
    setInspectionOpen(false)
    if (operation === 'set_missing_policy') {
      change({ column_id: next, policy: columns.find(item => item.id === next)?.missing_policy ?? defaultMissingPolicy })
      return
    }
    change(outlier ? { column_id: next } : { ...params, column_id: next, mode_row_id: undefined, mode_value: undefined, mappings: undefined, method: operation === 'fill_missing' ? undefined : params.method })
  }
  return <fieldset disabled={disabled} className="clean-fields">
    {!multi && pick('Target column', 'column_id', columns
      .filter(item => !outlier || item.logical_type === 'integer' || item.logical_type === 'decimal')
      .map(item => [item.id, item.name]), clearOnChange)}
    {operation === 'set_missing_policy' && selected && <PolicyFields key={column}
      policy={(params.policy as MissingPolicy | undefined) ?? defaultMissingPolicy}
      change={policy => patch({ policy })} />}
    {operation === 'fill_missing' && <>
      {selected?.missing_policy && <p>Fill acts on stored null or absent fields. Use placeholder conversion to change stored text.</p>}
      {pick('Method', 'method', [
        ...(numerical ? [['mean', 'Mean'], ['median', 'Median']] as Entry[] : []),
        ['mode', 'Mode'], ['custom', 'Custom replacement'], ['forward', 'Forward fill'], ['backward', 'Backward fill'],
      ], next => { setInspectionOpen(false); change({ column_id: column, method: next }) })}
      {method === 'custom' && value('Replacement', 'replacement', numerical ? ['number', 'null'] : logical === 'boolean' ? ['boolean', 'null'] : undefined)}
      {missingHelp[method] && <p className="clean-help">{missingHelp[method]}</p>}
      {(method === 'mean' || method === 'median') && <>
        <Checkbox label="Allow rounding to 34 significant digits if needed" aria-describedby={roundingHelp}
          checked={Boolean(params.allow_rounding)} onChange={event => patch({ allow_rounding: event.target.checked })} />
        <p id={roundingHelp} className="clean-help">For a result that cannot be stored exactly, this keeps 34 meaningful digits, regardless of the decimal point. With rounding disabled, choose another method if the result is inexact.</p>
      </>}
    </>}
    {operation === 'remove_missing_rows' && pick('Missing scope', 'match', [['any', 'Any selected column is missing'], ['all', 'All selected columns are missing']])}
    {operation === 'convert_placeholders' && <>
      {pick('Match', 'match', [['empty', 'Empty strings'], ['whitespace', 'Whitespace-only strings'], ['literal', 'Exact literal text']],
        next => change({ column_id: column, match: next }))}
      {params.match === 'literal' && <>
        <Input label="Literal text" maxLength={4096} value={String(params.value ?? '')} onChange={event => patch({ value: event.target.value })} />
        {bool('Case sensitive', 'case_sensitive', true)}
      </>}
      <p>Matched text becomes explicit null. Existing absent fields are preserved.</p>
    </>}
    {operation === 'remove_duplicates' && <>
      {pick('Duplicate scope', 'scope', [['full', 'Entire row'], ['selected', 'Selected columns']],
        next => patch({ scope: next, column_ids: [] }))}
      {pick('Retention', 'keep', [['first', 'Keep first'], ['last', 'Keep last']])}
      {params.keep && <p className="clean-help">{params.keep === 'first' ? 'Keeps the earliest row in each group.' : 'Keeps the latest row in each group.'} Uses committed row order.</p>}
      {scope === 'selected' && <p>Rows can differ in other columns. Review the evidence before removing them.</p>}
    </>}
    {(operation === 'remove_missing_rows' || (operation === 'remove_duplicates' && scope === 'selected')) &&
      <fieldset className="clean-options"><legend>Scope columns</legend>
        {columns.map(item => <Checkbox key={item.id} label={item.name} checked={selectedColumns.includes(item.id)}
          onChange={() => patch({ column_ids: selectedColumns.includes(item.id) ? selectedColumns.filter(id => id !== item.id) : [...selectedColumns, item.id] })} />)}
      </fieldset>}
    {outlier && <>
      {pick('Detection method', 'method', [['iqr', 'IQR'], ['zscore', 'Z-score']],
        next => { setInspectionOpen(false); patch({ method: next, row_ids: [], scope: undefined }) })}
      <p>Potential outliers can be legitimate values. Inspect before choosing a treatment.</p>
      {pick('Treatment', 'treatment', [['remove', 'Remove rows'], ['cap', 'Cap values at bounds'], ['replace', 'Replace values']],
        next => patch({ treatment: next, replacement: undefined }))}
      {outlierHelp[String(params.treatment)] && <p className="clean-help">{outlierHelp[String(params.treatment)]}</p>}
      {params.treatment === 'replace' && value('Replacement', 'replacement', ['number'])}
      {pick('Treatment scope', 'scope', [['selected', 'Only selected flagged rows'], ['all', 'Every flagged row']],
        next => patch({ scope: next, row_ids: [] }))}
      {scope === 'all' && <p role="status">Every row flagged by this method in the selected column is in scope.</p>}
      {scope === 'selected' && <p>{((params.row_ids ?? []) as string[]).length} selected</p>}
    </>}
    {operation === 'clean_text' && pick('Method', 'method', [['trim', 'Trim outer whitespace'], ['normalize_whitespace', 'Normalize repeated whitespace'],
      ['lower', 'Lowercase'], ['upper', 'Uppercase'], ['title', 'Title case']])}
    {operation === 'find_replace' && <>
      {pick('Match method', 'method', [['exact', 'Exact stored value'], ['substring', 'Literal substring']],
        next => change({ column_id: column, method: next }))}
      {value('Search value', 'source', method === 'substring' ? ['text'] : undefined)}
      {value('Replacement', 'replacement', method === 'substring' ? ['text'] : undefined)}
      {bool('Case sensitive', 'case_sensitive', true)}
    </>}
    {operation === 'map_categories' && column && <SuggestionsPanel key={column} target={dataset} column={column}
      mappings={(params.mappings ?? []) as Mapping[]} change={mappings => patch({ mappings })} />}
    {operation === 'map_categories' && <p>{((params.mappings ?? []) as Mapping[]).length} mappings. Choose source labels and enter each canonical label.</p>}
    {selected && (operation === 'convert_type' || operation === 'parse_format_date') && <TypeEvidence column={selected} />}
    {operation === 'convert_type' && <>
      {pick('Target type', 'target', normalTypes, next => change({ column_id: column, target: next, failures: params.failures ?? 'reject' }))}
      {pick('Failure policy', 'failures', failures)}
      <p className="clean-help">{failureHelp[String(params.failures ?? 'reject')]}</p>
      {['integer', 'decimal'].includes(String(params.target)) && bool('Allow removal of leading zeros', 'allow_identifier_loss')}
      {['integer', 'decimal'].includes(String(params.target)) && <>
        {pick('Numeric locale', 'numeric_locale', [['plain', 'Plain decimal point'], ['en_US', '1,234.56'], ['de_DE', '1.234,56'], ['fr_FR', '1 234,56']])}
        {pick('Currency symbol', 'currency', [['$', '$'], ['€', '€'], ['£', '£'], ['¥', '¥'], ['₹', '₹']],
          next => patch({ currency: next || null }))}
        <p className="clean-help">A selected symbol is stripped from matching values. Use one currency unit per column.</p>
        {pick('Percent interpretation', 'percent', [['reject', 'Reject percent text'], ['fraction', 'Fraction (12% → 0.12)'], ['points', 'Points (12% → 12)']])}
        {bool('Allow parentheses for negative numbers', 'accounting')}
      </>}
      {params.target === 'boolean' && pick('Boolean tokens', 'boolean_tokens', [['true_false', 'True / false'], ['extended_v2', 'True / false, yes / no, on / off, y / n, 1 / 0']])}
    </>}
    {operation === 'parse_format_date' && <>
      {pick('Date operation', 'method', [['parse_date', 'Parse date'], ['parse_datetime', 'Parse datetime'], ['format_text', 'Format as stored text']],
        next => change({ column_id: column, method: next, format: next === 'parse_datetime' ? 'iso' : undefined, flexible_date: next === 'parse_date', failures: params.failures ?? 'reject' }))}
      {pick('Format', 'format', method === 'parse_datetime' ? dateFormats.slice(0, 1) : dateFormats)}
      {method === 'parse_date' && <p className="clean-help">Day and month may use one or two digits. Local dates accept slash, dot, or hyphen separators.</p>}
      {pick('Failure policy', 'failures', failures)}
      <p className="clean-help">{failureHelp[String(params.failures ?? 'reject')]}</p>
      {method !== 'parse_datetime' && bool('Allow loss of time and timezone for date-only output', 'allow_time_loss')}
    </>}
    {!!column && inspection && <div className="clean-fields">
      <Button variant="outline" onClick={() => setInspectionOpen(open => !open)} aria-expanded={inspectionOpen}>
        {inspectionOpen ? 'Hide values' : inspection === 'mode' ? 'Inspect most frequent values' : inspection === 'categories' ? 'Browse stored categories' : 'Inspect flagged observations'}
      </Button>
      {inspectionOpen && <InspectionOptions key={`${column}/${inspection}`} dataset={dataset} column={column}
        kind={inspection} params={params} patch={patch} refresh={refresh} />}
    </div>}
  </fieldset>
}

function PolicyFields({ policy, change }: { policy: MissingPolicy; change: (policy: MissingPolicy) => void }) {
  const [tokens, setTokens] = useState(() => policy.tokens.join('\n'))
  return <div className="clean-fields">
    <p>Null and absent fields always count as missing. This policy changes analysis while preserving stored values.</p>
    <Checkbox label="Count empty text as missing" checked={policy.empty} onChange={event => change({ ...policy, empty: event.target.checked })} />
    <Checkbox label="Count whitespace-only text as missing" checked={policy.whitespace} onChange={event => change({ ...policy, whitespace: event.target.checked })} />
    <label>Exact placeholder tokens, one per line
      <textarea rows={3} maxLength={2580} value={tokens} onChange={event => {
        const text = event.target.value
        setTokens(text)
        change({ ...policy, tokens: text.split('\n').filter(token => token !== '') })
      }} />
    </label>
  </div>
}
