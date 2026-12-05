import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('checks the API and displays its successful response', async () => {
  const fetchHealth = vi.fn().mockResolvedValue(Response.json({ status: 'ok' }))
  vi.stubGlobal('fetch', fetchHealth)
  render(<App />)

  expect(screen.getByRole('status').textContent).toBe('Checking backend connection…')
  expect((screen.getByRole('button') as HTMLButtonElement).disabled).toBe(true)
  expect(await screen.findByText('Backend connected.')).toBeTruthy()
  expect(fetchHealth).toHaveBeenCalledWith('/api/v1/health', expect.objectContaining({ cache: 'no-store' }))
})

test('reports a network failure and can retry', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockRejectedValueOnce(new TypeError('Network error'))
    .mockResolvedValueOnce(Response.json({ status: 'ok' })))
  render(<App />)

  expect(await screen.findByText(/Backend unavailable/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Check again' }))
  expect(await screen.findByText('Backend connected.')).toBeTruthy()
})

test.each([
  Response.json({ status: 'ok' }, { status: 503 }),
  Response.json({ status: 'unexpected' }),
  new Response('<html></html>'),
])('reports an invalid health response as unavailable', async (response) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response))
  render(<App />)

  expect(await screen.findByText(/Backend unavailable/)).toBeTruthy()
})
