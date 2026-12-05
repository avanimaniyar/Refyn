import { Building2, FileUp, LockKeyhole, ShoppingBag, Users } from 'lucide-react'
import { useId, useRef, useState } from 'react'
import { ConnectionStatus } from './ConnectionStatus'
import { Header } from './Header'
import { Button, Dialog } from './ui/controls'

const samples = [
  { name: 'Retail sales', description: 'Orders, products and sales transactions.', Icon: ShoppingBag },
  { name: 'Customer records', description: 'Customer fields with common data quality issues.', Icon: Users },
  { name: 'Housing prices', description: 'Property attributes and sale prices.', Icon: Building2 },
]

function FileDropZone() {
  const input = useRef<HTMLInputElement>(null)
  const dragDepth = useRef(0)
  const feedbackId = useId()
  const [dragging, setDragging] = useState(false)
  const [message, setMessage] = useState('')

  function select(files: FileList | null) {
    if (!files?.length) return
    if (files.length !== 1) {
      setMessage('Choose one file at a time.')
      return
    }
    const { name } = files[0]
    if (!/\.(csv|xlsx|json)$/i.test(name)) {
      setMessage('Choose a CSV, Excel (.xlsx), or JSON file.')
      return
    }
    setMessage(`Selected ${name} locally. File import is not available yet.`)
  }

  return (
    <section
      className="drop-zone"
      aria-labelledby="drop-heading"
      data-dragging={dragging}
      onDragEnter={event => {
        event.preventDefault()
        if (!Array.from(event.dataTransfer.types).includes('Files')) return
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
      <p>CSV, Excel (.xlsx) or JSON</p>
      <input hidden type="file" ref={input} aria-label="Choose a dataset file" accept=".csv,.xlsx,.json"
        onChange={event => {
          select(event.currentTarget.files)
          event.currentTarget.value = ''
        }}
      />
      <Button aria-describedby={message ? feedbackId : undefined} onClick={() => input.current?.click()}>
        Browse files
      </Button>
      <p id={feedbackId} className="file-feedback" role="status">{message}</p>
    </section>
  )
}

export function Home() {
  return (
    <>
      <Header />
      <main id="main-content" className="home" tabIndex={-1}>
        <section className="home-intro" aria-labelledby="home-heading">
          <p className="eyebrow">YOUR DATA WORKSPACE</p>
          <h1 id="home-heading">Clarity begins with data.</h1>
          <p>Import, understand and prepare your datasets with confidence.</p>
        </section>
        <FileDropZone />
        <div className="privacy">
          <LockKeyhole size={15} aria-hidden="true" />
          <Dialog title="Temporary workspace" description="This preview shows the selected filename in your browser. Refyn does not read, upload, or store the file contents."
            trigger={<Button variant="quiet" className="privacy-button">Temporary workspace &amp; privacy</Button>}
          />
          <span>This preview does not upload files.</span>
        </div>
        <section className="samples" aria-labelledby="samples-heading">
          <div className="sample-heading">
            <h2 id="samples-heading">Sample datasets</h2>
            <p>Coming soon</p>
          </div>
          <ul className="sample-grid">
            {samples.map(({ name, description, Icon }) => (
              <li key={name}>
                <Icon size={19} aria-hidden="true" />
                <h3>{name}</h3>
                <p>{description}</p>
              </li>
            ))}
          </ul>
        </section>
        <footer className="home-footer">
          <ConnectionStatus />
       </footer>
      </main>
    </>
  )
}
