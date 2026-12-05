import { useEffect, useRef, useState } from 'react'
import { checkHealth } from './api/health'
import { Button } from './ui/controls'
import { ErrorState, LoadingState, StatusIndicator } from './ui/presentation'

export function ConnectionStatus() {
  const [status, setStatus] = useState<'checking' | 'connected' | 'unavailable'>('checking')
  const [attempt, setAttempt] = useState(0)
  const announcement = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)])

    void checkHealth(signal).then(
      () => { if (!controller.signal.aborted) setStatus('connected') },
      () => { if (!controller.signal.aborted) setStatus('unavailable') },
    )
    return () => controller.abort()
  }, [attempt])

  return (
    <div className="connection">
      <div role="status" tabIndex={-1} ref={announcement}>
        {status === 'checking' && <LoadingState>Connecting…</LoadingState>}
        {status === 'connected' && <StatusIndicator tone="success">Workspace connected</StatusIndicator>}
        {status === 'unavailable' && <ErrorState announce={false}>Connection unavailable</ErrorState>}
      </div>
      {status === 'unavailable' && (
        <Button variant="quiet" onClick={() => {
          announcement.current?.focus()
          setStatus('checking')
          setAttempt(previous => previous + 1)
        }}>Retry connection</Button>
      )}
    </div>
  )
}
