import { TypeEvidence } from './exploration/TypeEvidence'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  cancelImport, configureImport, confirmImport, ImportRequestError, stageImport,
} from './api/imports'
import type { DatasetSummary, ImportOptions, ImportSource, Preview } from './api/imports'
import { Button, Checkbox, Input, Select } from './ui/controls'
import { ErrorState, LoadingState, StatusIndicator, Table } from './ui/presentation'

const defaultOptions: ImportOptions = { delimiter: null, encoding: null, header_row: 1, sheet: null }
const number = new Intl.NumberFormat()
const fractionalNumber = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
const fileSizeUnits = ['B', 'KiB', 'MiB', 'GiB', 'TiB'] as const

export function formatFileSize(bytes: number) {
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < fileSizeUnits.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${fractionalNumber.format(value)} ${fileSizeUnits[unit]}`
}

// The import API supplies plain messages. Classify known preservation notices here
// and keep unknown messages visible as warnings.
const informationalMessages = new Set([
  'CSV values, including empty strings and text such as NA, are preserved as written.',
  'Leading-zero identifiers were preserved.',
  'Missing JSON fields and explicit nulls both display as null. The stored dataset distinguishes them.',
  'JSON decimals and large integers display as text to preserve their precision.',
  'Long values are shortened in the preview. Full values are preserved.',
])

function ImportNotices({ messages, tone }: { messages: string[]; tone: 'info' | 'warning' }) {
  if (!messages.length) return null
  const label = tone === 'info' ? 'Import notes' : 'Import warnings'
  return (
    <section aria-label={label} className={`import-notices import-notices--${tone}`}>
      <StatusIndicator tone={tone}>{label}</StatusIndicator>
      <ul>{messages.map(message => <li key={message}>{message}</li>)}</ul>
    </section>
  )
}

function numericColumn(type: DatasetSummary['columns'][number]['logical_type'] | undefined) {
  return type === 'integer' || type === 'decimal'
}

export function DatasetDetails({ dataset }: { dataset: DatasetSummary }) {
  return (
    <dl className="dataset-details">
      <div><dt>Format</dt><dd>{dataset.format.toUpperCase()}</dd></div>
      <div><dt>File size</dt><dd title={`${number.format(dataset.size_bytes)} bytes`}>{formatFileSize(dataset.size_bytes)}</dd></div>
      <div><dt>Rows</dt><dd>{number.format(dataset.row_count)}</dd></div>
      <div><dt>Columns</dt><dd>{number.format(dataset.column_count)}</dd></div>
    </dl>
  )
}

function PreviewRows({ preview }: { preview: Preview }) {
  const dataset = preview.dataset
  if (!dataset) return null
  return (
    <>
      <DatasetDetails dataset={dataset} />
      <ImportNotices messages={dataset.warnings.filter(message => informationalMessages.has(message))} tone="info" />
      <ImportNotices messages={dataset.warnings.filter(message => !informationalMessages.has(message))} tone="warning" />
      <Table scrollClassName="preview-scroll" className="preview-table"
        caption={`Preview · ${preview.rows.length} of ${number.format(dataset.row_count)} rows`}>
        <thead>
          <tr>
            <th scope="col" className="preview-row-number">Row</th>
            {dataset.columns.map(column => (
              <th scope="col" key={column.name} className={numericColumn(column.logical_type) ? 'preview-number' : undefined}>
                {column.name}
                <span className="column-type" title={`Storage dtype: ${column.storage_dtype}`}>{column.logical_type}</span>
                <TypeEvidence column={column} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{preview.rows.map((row, index) => (
          <tr key={index}>
            <th scope="row" className="preview-row-number">{number.format(index + 1)}</th>
            {row.map((value, column) => (
              <td key={column} className={typeof value === 'number' ||
                (typeof value === 'string' && value !== '' && numericColumn(dataset.columns[column]?.logical_type))
                ? 'preview-number' : undefined}>
                {value === null ? <span className="null-value">null</span> :
                  value === '' ? <span className="null-value">empty text</span> : String(value)}
              </td>
            ))}
          </tr>
        ))}</tbody>
      </Table>
    </>
  )
}

function ImportSettings({ format, options, sheets, disabled, onChange }: {
  format: ImportSource['format']
  options: ImportOptions
  sheets: string[]
  disabled: boolean
  onChange: (options: ImportOptions) => void
}) {
  if (format === 'json') return null
  return (
    <fieldset className="import-settings" disabled={disabled}>
      <legend>Import settings</legend>
      {format === 'csv' && <>
        <Select label="Delimiter" value={options.delimiter ?? ''} onChange={event => {
          const delimiter = event.target.value as Exclude<ImportOptions['delimiter'], null> | ''
          onChange({ ...options, delimiter: delimiter || null })
        }}>
          <option value="">Auto detect</option><option value=",">Comma</option>
          <option value=";">Semicolon</option><option value={'\t'}>Tab</option><option value="|">Pipe</option>
        </Select>
        <Select label="Encoding" value={options.encoding ?? ''} onChange={event => {
          const encoding = event.target.value as Exclude<ImportOptions['encoding'], null> | ''
          onChange({ ...options, encoding: encoding || null })
        }}>
          <option value="">Auto select</option><option value="utf-8-sig">UTF-8</option>
          <option value="utf-16">UTF-16 with BOM</option><option value="cp1252">Windows-1252</option>
        </Select>
      </>}
      {format === 'xlsx' && sheets.length > 0 && (
        <Select label="Worksheet" value={options.sheet ?? ''} onChange={event => {
          onChange({ ...options, sheet: event.target.value || null })
        }}>
          <option value="">Choose a worksheet</option>
          {sheets.map(sheet => <option key={sheet}>{sheet}</option>)}
        </Select>
      )}
      <Input label="Header row" type="number" min={0} max={100} step={1} required
        value={options.header_row ?? 0} onChange={event => {
          onChange({ ...options, header_row: event.target.valueAsNumber === 0 ? null : event.target.valueAsNumber })
        }} />
      <p>Use 0 when the file has no header row.</p>
    </fieldset>
  )
}

export function ImportWorkflow({ source, onClose }: { source: ImportSource; onClose: () => void }) {
  const navigate = useNavigate()
  const heading = useRef<HTMLHeadingElement>(null)
  const panel = useRef<HTMLElement>(null)
  const operation = useRef(false)
  const [options, setOptions] = useState(defaultOptions)
  const [preview, setPreview] = useState<Preview>()
  const [dirty, setDirty] = useState(false)
  const [add, setAdd] = useState(false)
  const [replace, setReplace] = useState(false)
  const [progress, setProgress] = useState('')
  const [error, setError] = useState('')
  const filename = source.kind === 'file' ? source.file.name : source.name

  useEffect(() => {
    panel.current?.scrollIntoView?.({ block: 'start' })
    heading.current?.focus({ preventScroll: true })
  }, [preview?.revision])

  async function run(message: string, action: () => Promise<void>) {
    if (operation.current) return
    operation.current = true
    setError('')
    setProgress(message)
    try {
      await action()
    } catch (failure) {
      if (preview && failure instanceof ImportRequestError
        && ['SESSION_EXPIRED', 'SESSION_REQUIRED', 'IMPORT_NOT_FOUND'].includes(failure.code ?? '')) {
        setPreview(undefined)
        setOptions(current => source.format === 'xlsx' ? { ...current, sheet: null } : current)
        setDirty(false)
        setAdd(false); setReplace(false)
        setError('This import preview is no longer available. Start a fresh preview to continue.')
      } else {
        setError(failure instanceof Error ? failure.message : 'Import failed. Try again.')
      }
    } finally {
      setProgress('')
      operation.current = false
    }
  }

  function prepare() {
    void run(preview ? 'Parsing the selected configuration…' : 'Sending source and preparing preview…', async () => {
      const result = preview
        ? await configureImport(preview.staged_import_id, options)
        : await stageImport(source, options)
      setOptions(result.options)
      setPreview(result)
      setDirty(false)
      setAdd(false); setReplace(false)
    })
  }

  const canPreview = !progress && (!preview || (dirty && (source.format !== 'xlsx' || !!options.sheet)))
  const canConfirm = preview?.dataset && !dirty && !progress && (!preview.replacing || add || replace)

  return (
    <section className="import-panel" aria-labelledby="import-heading" ref={panel}>
      <div className="import-review" role="region" aria-label="Import review content" tabIndex={0}>
        <header>
          <h2 id="import-heading" ref={heading} tabIndex={-1}>Review import</h2>
          <p>{filename}{source.kind === 'sample' && ' · Synthetic sample'}</p>
        </header>
        <form onSubmit={event => { event.preventDefault(); if (canPreview) prepare() }}>
          {(source.kind === 'file' || preview) && <ImportSettings format={source.format} options={options} sheets={preview?.sheets ?? []}
            disabled={!!progress} onChange={value => { setOptions(value); setDirty(true) }} />}
          {(canPreview || (!preview && !!progress)) && <Button type="submit" variant="outline" disabled={!canPreview}>
            {source.format === 'xlsx' && !preview ? 'Read worksheets' : preview ? 'Update preview' : 'Preview dataset'}
          </Button>}
        </form>
        {preview && !preview.dataset && <p>Choose a worksheet and update the preview to review its rows.</p>}
        {preview?.dataset && !dirty && <PreviewRows preview={preview} />}
        {preview?.dataset && dirty && <p>Update the preview to review the new settings.</p>}
        {preview?.replacing && (
          <div className="import-notices import-notices--warning">
            <StatusIndicator tone="warning">Choose how to import this dataset. Replacement removes {preview.replacing_name ?? 'the active dataset'} and all its versions.</StatusIndicator>
            <Checkbox label="Add as another dataset" checked={add} disabled={!!progress}
              onChange={event => { setAdd(event.target.checked); setReplace(false) }} />
            <Checkbox label="Replace the active dataset" checked={replace} disabled={!!progress}
              onChange={event => { setReplace(event.target.checked); setAdd(false) }} />
          </div>
        )}
      </div>
      <footer className="import-footer" aria-label="Import actions">
        <div role="status">{progress && <LoadingState>{progress}</LoadingState>}</div>
        {error && <ErrorState>{error}</ErrorState>}
        <div className="import-actions">
          <Button variant="outline" disabled={!!progress} onClick={() => {
            if (!preview) { onClose(); return }
            void run('Canceling import…', async () => {
              await cancelImport(preview.staged_import_id)
              onClose()
            })
          }}>Cancel import</Button>
          <Button disabled={!canConfirm} onClick={() => {
            if (preview && canConfirm) void run('Confirming import…', async () => {
              await confirmImport(preview, replace, add)
              navigate('/workspace/overview')
            })
          }}>Confirm import</Button>
        </div>
      </footer>
    </section>
  )
}
