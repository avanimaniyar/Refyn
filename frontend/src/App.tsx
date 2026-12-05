import { useEffect, useState } from 'react'
import { checkHealth } from './api/health'

const messages = {
  checking: 'Checking backend connection…',
  connected: 'Backend connected.',
  unavailable: 'Backend unavailable. Start the backend and retry.',
}

export function App() {
  const [status, setStatus] = useState<keyof typeof messages>('checking')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const timeout = AbortSignal.timeout(5000)
    const signal = AbortSignal.any([controller.signal, timeout])

    void checkHealth(signal).then(
      () => {
        if (!controller.signal.aborted) setStatus('connected')
      },
      () => {
        if (!controller.signal.aborted) setStatus('unavailable')
      },
    )

    return () => controller.abort()
  }, [attempt])

  return (
    <main className="mx-auto max-w-3xl px-6 py-16 sm:px-12 sm:py-24">
      <header className="border-b border-refyn-border pb-8">
        <h1 className="font-serif text-6xl leading-none text-refyn-plum">refyn</h1>
        <p className="mt-4 text-xs font-semibold tracking-widest uppercase">
          Data Preparation &amp; Analytics Studio
        </p>
      </header>
      <section aria-labelledby="connection-heading" className="mt-8 rounded-sm border border-refyn-border bg-white p-6">
        <h2 id="connection-heading" className="text-lg font-semibold">Backend connection</h2>
        <p role="status" className="mt-2">{messages[status]}</p>
        <button
          type="button"
          disabled={status === 'checking'}
          onClick={() => {
            setStatus('checking')
            setAttempt(attempt + 1)
          }}
          className="mt-5 rounded-sm bg-refyn-plum px-4 py-2 text-sm font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-refyn-plum disabled:opacity-60"
        >
          Check again
        </button>
      </section>
    </main>
  )
}
