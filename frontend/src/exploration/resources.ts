import { useCallback, useEffect, useState } from 'react'
import { ImportRequestError } from '../api/imports'

type Loader<T> = (signal: AbortSignal) => Promise<T>
type Resource<T> = { loader: Loader<T>; attempt: number; data?: T; error?: Error }

export function useResource<T>(loader: Loader<T>, refreshWorkspace: () => void) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Resource<T>>()
  useEffect(() => {
    const controller = new AbortController()
    void loader(controller.signal).then(
      data => { if (!controller.signal.aborted) setResult({ loader, attempt, data }) },
      (failure: unknown) => {
        if (controller.signal.aborted) return
        const error = failure instanceof Error ? failure : new Error('The request could not be completed.')
        setResult({ loader, attempt, error })
        if (error instanceof ImportRequestError && [401, 404, 409].includes(error.status)) refreshWorkspace()
      },
    )
    return () => controller.abort()
  }, [loader, attempt, refreshWorkspace])

  const current = result?.loader === loader && result.attempt === attempt ? result : undefined
  return {
    loading: !current, data: current?.data, error: current?.error,
    retry: useCallback(() => setAttempt(value => value + 1), []),
  }
}
