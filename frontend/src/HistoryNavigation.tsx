
import { Redo2, Undo2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { navigateHistory } from './api/history'
import type { Direction } from './api/history'
import { ImportRequestError } from './api/imports'
import type { Dataset } from './api/imports'
import type { MutationGate } from './Transform'
import { Button, Dialog, Tooltip } from './ui/controls'
import { ErrorState, LoadingState, StatusIndicator } from './ui/presentation'

type Confirmation = { direction: Direction; preview: string; dataset: Dataset }

export function HistoryNavigation({ dataset, gate, refresh, onCommit }: {
  dataset: Dataset | null; gate: MutationGate; refresh: () => void
  onCommit: (dataset: Dataset, base: string) => void
}) {
  const [pending, setPending] = useState<Direction>()
  const [confirmation, setConfirmation] = useState<Confirmation>()
  const [notice, setNotice] = useState<{ id: string; revision?: number; text: string }>()
  const [error, setError] = useState('')
  const undo = useRef<HTMLButtonElement>(null)
  const redo = useRef<HTMLButtonElement>(null)
  const prompt = confirmation && dataset?.id === confirmation.dataset.id
    && dataset.history_revision === confirmation.dataset.history_revision ? confirmation : undefined

  async function move(current: Dataset, direction: Direction, discard?: string) {
    const release = gate.begin()
    if (!release) return
    setPending(direction)
    setError('')
    setNotice(undefined)
    try {
      const result = await navigateHistory(current, direction, discard)
      if (result.id !== current.id || result.history_revision !== (current.history_revision ?? 0) + 1) {
        throw new ImportRequestError('History changed. Reloading the workspace.', 409)
      }
      onCommit(result, current.active_version.id)
      setNotice({ id: result.id, revision: result.history_revision, text: `${result.active_version.number} is now active.` })
      setConfirmation(undefined)
      if (discard) requestAnimationFrame(() => {
        const next = result.can_undo ? undo.current : redo.current
        next?.focus()
      })
    } catch (failure) {
      if (failure instanceof ImportRequestError && failure.code === 'PENDING_PREVIEW'
        && failure.details && typeof failure.details === 'object'
        && 'preview_id' in failure.details && typeof failure.details.preview_id === 'string') {
        setConfirmation({ direction, preview: failure.details.preview_id, dataset: current })
      } else {
        setConfirmation(undefined)
        setError(failure instanceof Error ? failure.message : 'Could not change the active version.')
        if (failure instanceof ImportRequestError && [401, 404, 409].includes(failure.status)) refresh()
      }
    } finally {
      release()
      setPending(undefined)
    }
  }

  return <>
    {(['undo', 'redo'] as const).map(direction => {
      const label = direction === 'undo' ? 'Undo' : 'Redo'
      const Icon = direction === 'undo' ? Undo2 : Redo2
      const available = direction === 'undo' ? dataset?.can_undo : dataset?.can_redo
      return <Tooltip key={direction} label={label}>
        <Button ref={direction === 'undo' ? undo : redo} variant="quiet" title={label} aria-label={label}
          aria-busy={pending === direction} disabled={!available || gate.busy || !!prompt}
          onClick={() => { if (dataset) void move(dataset, direction) }}><Icon size={17} aria-hidden="true" /></Button>
      </Tooltip>
    })}
    <div className="history-navigation-feedback" aria-live="polite">
      {pending && <LoadingState>{pending === 'undo' ? 'Undoing…' : 'Redoing…'}</LoadingState>}
      {error && <ErrorState>{error}</ErrorState>}
      {notice && notice.id === dataset?.id && notice.revision === dataset?.history_revision &&
        <StatusIndicator tone="success">{notice.text}</StatusIndicator>}
    </div>
    <Dialog open={!!prompt} onOpenChange={open => {
      if (!open && !pending) {
        setConfirmation(undefined)
        requestAnimationFrame(() => (prompt?.direction === 'undo' ? undo : redo).current?.focus())
      }
    }} title="Discard pending preview?" description="Changing versions discards this unapplied candidate. You can keep reviewing it by canceling.">
      {pending && <div role="status"><LoadingState>Changing active version…</LoadingState></div>}
      <div className="history-actions">
        <Button variant="outline" disabled={!!pending} onClick={() => {
          setConfirmation(undefined)
          requestAnimationFrame(() => (prompt?.direction === 'undo' ? undo : redo).current?.focus())
        }}>Keep preview</Button>
        <Button disabled={!!pending} onClick={() => { if (prompt) void move(prompt.dataset, prompt.direction, prompt.preview) }}>
          {prompt?.direction === 'redo' ? 'Discard preview and redo' : 'Discard preview and undo'}
        </Button>
      </div>
    </Dialog>
  </>
}
