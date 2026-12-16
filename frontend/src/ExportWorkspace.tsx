import { WorkflowDownloads } from './Pipelines'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Dataset } from './api/imports'
import { ImportRequestError } from './api/imports'
import { exportArtifact, getExportOptions } from './api/exports'
import { useResource } from './exploration/resources'
import { Button, Checkbox, Select } from './ui/controls'
import { formatMagnitude } from './ui/numbers'
import { ErrorState, LoadingState } from './ui/presentation'

type Format = 'csv' | 'xlsx' | 'json'
const formats = { csv: 'CSV', xlsx: 'Excel (.xlsx)', json: 'JSON records' } as const
const labels = { data: 'dataset', 'quality-report': 'quality report', history: 'transformation history', replay: 'Python bundle' } as const
type Artifact = keyof typeof labels

export function ExportWorkspace({ dataset, refresh }: { dataset: Dataset; refresh: () => void }) {
  const [selection, setSelection] = useState('')
  const [format, setFormat] = useState<Format>('csv')
  const [delimiter, setDelimiter] = useState(',')
  const [headers, setHeaders] = useState(true)
  const [bom, setBom] = useState(false)
  const [pretty, setPretty] = useState(false)
  const [busy, setBusy] = useState<Artifact>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const pending = useRef<AbortController | null>(null)
  const id = dataset.id
  const active = dataset.active_version.id
  const revision = dataset.history_revision
  const requested = selection || active
  const load = useCallback(async (signal: AbortSignal) => {
    const response = await getExportOptions(id, requested, signal)
    if (revision !== undefined && response.dataset.history_revision !== revision) {
      throw new ImportRequestError('History changed. Reloading available versions.', 409, 'STALE_HISTORY')
    }
    return response
  }, [id, requested, revision])
  const result = useResource(load, refresh)
  const options = result.data
  const version = options?.dataset.active_version
  const ready = !!version && options?.dataset.id === id && version.id === requested
  useEffect(() => () => { pending.current?.abort() }, [])
  const available = options?.versions ?? []
  const selected = available.find(item => item.id === requested) ?? version

  async function save(kind: Artifact) {
    if (!ready || !version || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(kind)
    setNotice('')
    setError('')
    const query = new URLSearchParams({ version_id: version.id })
    if (kind === 'data') {
      query.set('format', format)
      if (format === 'csv') {
        query.set('delimiter', delimiter)
        query.set('headers', String(headers))
        query.set('bom', String(bom))
      }
      if (format === 'json') query.set('pretty', String(pretty))
    }
    try {
      const { filename, blob } = await exportArtifact(id, kind, query, controller.signal)
      if (controller.signal.aborted) return
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      try {
        link.click()
        setNotice(`Download initiated for ${version.number} ${labels[kind]}.`)
      } finally {
        link.remove()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (failure) {
      if (!controller.signal.aborted) {
        setError(failure instanceof Error ? failure.message : 'The download failed.')
        if (failure instanceof ImportRequestError && [401, 404].includes(failure.status)) refresh()
      }
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(undefined)
    }
  }

  const warnings = (key: string) => <ul className="export-warnings">{options?.warnings[key]?.map(item => <li key={item}>{item}</li>)}</ul>
  return <section className="export-workspace" aria-label="Download dataset and reports">
    <div className="export-version">
      <Select label="Version to export" value={selection} disabled={!!busy} onChange={event => {
        setSelection(event.target.value); setError(''); setNotice('')
      }}>
        <option value="">Active version · {dataset.active_version.number}</option>
        {selection && !available.some(item => item.id === selection) && <option value={selection}>Selected historical version</option>}
        {available.map(item => <option key={item.id} value={item.id}>{item.number}{item.id === dataset.original_version.id ? ' · Original' : ''}</option>)}
      </Select>
      {ready && selected && <p>{dataset.filename} · {selected.number} · {formatMagnitude(selected.row_count)} {selected.row_count === 1 ? 'row' : 'rows'} · {formatMagnitude(selected.column_count)} {selected.column_count === 1 ? 'column' : 'columns'} · Structural quality {options?.quality_score == null ? 'unavailable' : `${formatMagnitude(options.quality_score)}%`}</p>}
      {result.loading && <div role="status"><LoadingState>Loading export options…</LoadingState></div>}
      {result.error && <><ErrorState>{result.error.message}</ErrorState>
        <Button variant="outline" onClick={result.retry}>Retry options</Button></>}
    </div>
    <div className="export-layout">
      <section className="transform-panel" aria-label="Dataset export">
        <h2>Dataset download</h2>
        <Select label="File format" value={format} disabled={!!busy} onChange={event => setFormat(event.target.value as Format)}>
          {Object.entries(formats).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
        </Select>
        {format === 'csv' && <>
          <Select label="Delimiter" value={delimiter} disabled={!!busy} onChange={event => setDelimiter(event.target.value)}>
            <option value=",">Comma</option><option value=";">Semicolon</option><option value={'\t'}>Tab</option>
          </Select>
          <Checkbox label="Include column headers" checked={headers} disabled={!!busy} onChange={event => setHeaders(event.target.checked)} />
          <Checkbox label="Include UTF-8 BOM" checked={bom} disabled={!!busy} onChange={event => setBom(event.target.checked)} />
        </>}
        {format === 'json' && <Checkbox label="Pretty-print JSON" checked={pretty} disabled={!!busy} onChange={event => setPretty(event.target.checked)} />}
        {warnings(format)}
        {format === 'xlsx' && ready && !options?.xlsx_available && <p>This version exceeds the Excel cell limit. Choose CSV or JSON.</p>}
        <Button disabled={!ready || !!busy || (format === 'xlsx' && !options?.xlsx_available)} onClick={() => void save('data')}>Download {formats[format]}</Button>
      </section>
      <section className="transform-panel" aria-label="Reports and reproducibility">
        <h2>Reports and reproducibility</h2>
        <p>Open the standalone HTML report in a browser and use Print to save a PDF. Raw rows and example values are omitted.</p>
        <Button variant="outline" disabled={!ready || !!busy} onClick={() => void save('quality-report')}>Download HTML quality report</Button>
        {warnings('history')}
        <Button variant="outline" disabled={!ready || !!busy} onClick={() => void save('history')}>Download transformation history</Button>
        {warnings('replay')}
        <details><summary>Run the Python bundle</summary>
          <p>Extract the ZIP and open PowerShell in its directory. Run the following with Python 3.13 or 3.15.</p>
          <pre>python -m pip install -r requirements.txt{'\n'}python replay.py original-file output.jsonl</pre>
        </details>
        {!!options?.replay_unsupported.length && <ErrorState>Replay is unavailable for {options.replay_unsupported.join(', ')}.</ErrorState>}
        <Button variant="outline" disabled={!ready || !!busy || !!options?.replay_unsupported.length} onClick={() => void save('replay')}>Download Python replay bundle</Button>
      </section>
    </div>
    {ready && <WorkflowDownloads derived={!!dataset.lineage} key={requested} target={{ dataset_id:id, version_id:requested }} />}
    {busy && <div role="status"><LoadingState>Preparing {labels[busy]}…</LoadingState></div>}
    {error && <ErrorState>{error}</ErrorState>}
    {notice && <p role="status">{notice}</p>}
  </section>
}
