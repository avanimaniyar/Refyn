export async function checkHealth(signal: AbortSignal): Promise<void> {
  const response = await fetch('/api/v1/health', { signal, cache: 'no-store' })
  if (!response.ok) {
    throw new Error('Health request failed')
  }

  const payload: unknown = await response.json()
  if (
    typeof payload !== 'object' ||
    payload === null ||
    !('status' in payload) ||
    payload.status !== 'ok'
  ) {
    throw new Error('Unexpected health response')
  }
}
