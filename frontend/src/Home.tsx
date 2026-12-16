import { Building2, FileUp, LockKeyhole, ShoppingBag, Users } from 'lucide-react'
import { useId, useRef, useState } from 'react'
import type { Ref } from 'react'
import type { FileFormat, ImportSource } from './api/imports'
import { formatFileSize, ImportWorkflow } from './ImportWorkflow'
import { ConnectionStatus } from './ConnectionStatus'
import { hostedLimits, exportReminder } from './HostedNotice'
import { Header } from './Header'
import { Button, Dialog } from './ui/controls'

const samples = [
  { format: 'csv', id: 'retail-sales', name: 'Retail sales', description: 'Review duplicate orders and inconsistent region labels.', Icon: ShoppingBag },
  { format: 'json', id: 'customer-records', name: 'Customer records', description: 'Explore missing fields and compare ways to fill them.', Icon: Users },
  { format: 'csv', id: 'housing-prices', name: 'Housing prices', description: 'Open Analytics → Sensitivity to compare floor area and sale price with and without outliers.', Icon: Building2 },
] as const

function FileDropZone({ disabled, onSelect, browseRef, uploadLimit }: {
  uploadLimit?: number
  disabled: boolean
  onSelect: (source: ImportSource) => void
  browseRef: Ref<HTMLButtonElement>
}) {
  const input = useRef<HTMLInputElement>(null)
  const dragDepth = useRef(0)
  const feedbackId = useId()
  const formatsId = useId()
  const [dragging, setDragging] = useState(false)
  const [message, setMessage] = useState('')

  function select(files: FileList | null) {
    if (disabled || !files?.length) return
    if (files.length !== 1) {
      setMessage('Choose one file at a time.')
      return
    }
    const file = files[0]
    const format = file.name.toLowerCase().split('.').pop()
    if (!format || !/\.(csv|xlsx|json)$/i.test(file.name)) {
      setMessage('Choose a CSV, Excel (.xlsx), or JSON file.')
      return
    }
    if (!file.size) {
      setMessage('This file is empty.')
      return
    }
    if (uploadLimit !== undefined && file.size > uploadLimit) {
      setMessage(`Choose a file up to ${formatFileSize(uploadLimit)}.`)
      return
    }
    setMessage('')
    onSelect({ kind: 'file', file, format: format as FileFormat })
  }

  return (
    <section
      className="drop-zone"
      aria-labelledby="drop-heading"
      data-dragging={dragging}
      onDragEnter={event => {
        event.preventDefault()
        if (disabled || !Array.from(event.dataTransfer.types).includes('Files')) return
        dragDepth.current += 1
        setDragging(true)
      }}
      onDragOver={event => event.preventDefault()}
      onDragLeave={() => {
        dragDepth.current = Math.max(0, dragDepth.current - 1)
        if (dragDepth.current === 0) setDragging(false)
      }}
      onDrop={event => {
        event.preventDefault()
        dragDepth.current = 0
        setDragging(false)
        select(event.dataTransfer.files)
      }}
    >
      <div className="drop-icon"><FileUp size={20} aria-hidden="true" /></div>
      <h2 id="drop-heading">Drop your dataset here</h2>
      <p id={formatsId}>CSV, Excel (.xlsx) or JSON{uploadLimit !== undefined && ` · Up to ${formatFileSize(uploadLimit)}`}</p>
      <input hidden type="file" ref={input} aria-label="Choose a dataset file" accept=".csv,.xlsx,.json"
        onChange={event => {
          select(event.currentTarget.files)
          event.currentTarget.value = ''
        }}
      />
      <Button ref={browseRef} disabled={disabled} aria-describedby={message ? `${formatsId} ${feedbackId}` : formatsId} onClick={() => input.current?.click()}>
        Browse files
      </Button>
      <p id={feedbackId} className="file-feedback" role="status">{message}</p>
    </section>
  )
}

export function Home() {
  const limits = hostedLimits()
  const [source, setSource] = useState<ImportSource>()
  const browse = useRef<HTMLButtonElement>(null)
  const sampleButtons = useRef<Record<string, HTMLButtonElement | null>>({})

  function closeImport() {
    setSource(undefined)
    requestAnimationFrame(() => {
      const trigger = source?.kind === 'sample' ? sampleButtons.current[source.id] : browse.current
      trigger?.focus()
    })
  }

  return (
    <>
      <Header />
      <main id="main-content" className="home" tabIndex={-1}>
        <section className="home-intro" aria-labelledby="home-heading">
          <p className="eyebrow">YOUR DATA WORKSPACE</p>
          <h1 id="home-heading">Clarity begins with data.</h1>
          <p>Find gaps and outliers. Preview how cleaning changes your statistics, then export a reproducible workflow.</p>
        </section>
        <FileDropZone uploadLimit={limits?.upload} disabled={!!source} browseRef={browse} onSelect={setSource} />
        {source && <ImportWorkflow source={source} onClose={closeImport} />}
        <div className="privacy">
          <LockKeyhole size={15} aria-hidden="true" />
          <Dialog title="Temporary workspace" description={limits
            ? 'Refyn sends selected files to its server when you request a preview. Files are processed within Refyn and stored temporarily. A restart or inactivity can erase your workspace. You can end it early from the sidebar.'
            : 'Refyn sends selected files to its server when you request a preview. Files are processed within Refyn and stored temporarily. By default, unconfirmed previews expire after 15 minutes. Workspaces and their datasets expire after 2 hours of inactivity or 24 hours total. You can end a workspace early from the sidebar.'}
            trigger={<Button variant="quiet" className="privacy-button">Temporary workspace &amp; privacy</Button>}
          >
            {limits && <p>
              Dataset limits: {formatFileSize(limits.upload)} per file, {limits.rows.toLocaleString()} {limits.rows === 1 ? 'row' : 'rows'},
              {' '}{limits.columns.toLocaleString()} {limits.columns === 1 ? 'column' : 'columns'} and {limits.cells.toLocaleString()} cells.
            </p>}
          </Dialog>
          <span>{limits ? exportReminder : 'Files are sent to Refyn for temporary processing.'}</span>
        </div>
        {!source && (
          <section className="samples" aria-labelledby="samples-heading">
            <div className="sample-heading">
              <h2 id="samples-heading">Sample datasets</h2>
              <p>Synthetic data</p>
            </div>
            <ul className="sample-grid">
              {samples.map(({ id, name, description, format, Icon }) => (
                <li key={name}>
                  <Icon size={19} aria-hidden="true" />
                  <h3>{name}</h3>
                  <p>{description}</p>
                  <div className="sample-actions">
                    <Button variant="outline" aria-label={`Preview ${name}`}
                      ref={element => { sampleButtons.current[id] = element }}
                      onClick={() => setSource({ kind: 'sample', id, name, format })}>Use sample</Button>
                    <a href={`/api/v1/datasets/samples/${id}/download`} aria-label={`Download ${name}`}>Download {format.toUpperCase()}</a>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
        <footer className="home-footer">
          <ConnectionStatus />
        </footer>
      </main>
    </>
  )
}
