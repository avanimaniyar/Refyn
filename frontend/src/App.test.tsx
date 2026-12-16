import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { App } from './App'

function renderApp(path = '/') {
  return render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>)
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn().mockImplementation((path: string) => Promise.resolve(Response.json(
    path.endsWith('/sessions/current') ? { dataset: null } : { status: 'ok' },
  ))))
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('renders the editorial Home and sample descriptions without workspace navigation', async () => {
  renderApp()

  expect(screen.getByRole('heading', { name: 'Clarity begins with data.' })).toBeTruthy()
  expect(screen.getByText('DATA PREPARATION & ANALYTICS STUDIO')).toBeTruthy()
  expect(screen.getByText(/Sensitivity to compare floor area and sale price/)).toBeTruthy()
  for (const name of ['Retail sales', 'Customer records', 'Housing prices']) {
    expect(screen.getByRole('heading', { name })).toBeTruthy()
  }
  expect(screen.getByText('Synthetic data')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Download Customer records' }).textContent).toBe('Download JSON')
  expect(screen.getByRole('link', { name: 'Download Retail sales' }).textContent).toBe('Download CSV')
  expect(screen.queryByRole('navigation', { name: 'Workspace navigation' })).toBeNull()
  expect(await screen.findByText('Workspace connected')).toBeTruthy()
})

test('opens the file picker and selects a filename before requesting a preview', async () => {
  renderApp()
  const input = document.querySelector<HTMLInputElement>('input[type=file]')!
  const openPicker = vi.spyOn(input, 'click')
  fireEvent.click(screen.getByRole('button', { name: 'Browse files' }))
  expect(openPicker).toHaveBeenCalledOnce()

  fireEvent.change(input, { target: { files: [new File(['id'], 'orders.csv')] } })
  expect(screen.getByText('orders.csv')).toBeTruthy()
  await screen.findByText('Workspace connected')
  expect(fetch).toHaveBeenCalledTimes(1)
})

test('handles dropped files and rejects unsupported formats', async () => {
  renderApp()
  const zone = screen.getByRole('region', { name: 'Drop your dataset here' })
  fireEvent.drop(zone, { dataTransfer: { files: [new File(['{}'], 'sample.json')] } })
  expect(screen.getByText('sample.json')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Cancel import' }))
  fireEvent.drop(zone, { dataTransfer: { files: [new File([''], 'sample.exe')] } })
  expect(screen.getByText('Choose a CSV, Excel (.xlsx), or JSON file.')).toBeTruthy()
  await screen.findByText('Workspace connected')
})

test('opens and closes the privacy dialog and returns focus to its trigger', async () => {
  renderApp()
  const trigger = screen.getByRole('button', { name: 'Temporary workspace & privacy' })
  fireEvent.click(trigger)
  const dialog = screen.getByRole('dialog', { name: 'Temporary workspace' })
  expect(dialog.textContent).toContain('Files are processed within Refyn and stored temporarily')
  fireEvent.keyDown(dialog, { key: 'Escape' })
  expect(screen.queryByRole('dialog')).toBeNull()
  await waitFor(() => expect(document.activeElement).toBe(trigger))
  await screen.findByText('Workspace connected')
})

test('navigates all workspace routes with active links and disabled dataset actions', async () => {
  renderApp()
  fireEvent.click(screen.getByRole('link', { name: 'Workspace' }))
  expect(screen.getByRole('heading', { name: 'Overview' })).toBeTruthy()

  await screen.findByRole('heading', { name: 'No dataset loaded' })
  const nav = within(screen.getByRole('navigation', { name: 'Workspace navigation' }))
  for (const name of ['Overview', 'Data Explorer', 'Data Quality', 'Clean', 'Transform', 'Analytics', 'History', 'Export']) {
    const link = nav.getByRole('link', { name })
    fireEvent.click(link)
    expect(link.getAttribute('aria-current')).toBe('page')
    expect(screen.getByRole('heading', { name, level: 1 })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'No dataset loaded' })).toBeTruthy()
  }

  for (const name of ['Undo', 'Redo', 'Export']) {
    expect(screen.getByRole<HTMLButtonElement>('button', { name }).disabled).toBe(true)
  }
  fireEvent.click(screen.getByRole('link', { name: 'Back to Home' }))
  expect(screen.getByRole('heading', { name: 'Clarity begins with data.' })).toBeTruthy()
  await screen.findByText('Workspace connected')
})

test('deep-links and keeps navigation accessible with the sidebar collapsed', async () => {
  renderApp('/workspace/data-explorer')
  expect(screen.getByRole('heading', { name: 'Data Explorer' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
  expect(screen.getByRole('button', { name: 'Expand sidebar' }).getAttribute('aria-expanded')).toBe('false')
  fireEvent.click(screen.getByRole('link', { name: 'Analytics' }))
  expect(screen.getByRole('heading', { name: 'Analytics' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }))
  expect(screen.getByRole('button', { name: 'Collapse sidebar' }).getAttribute('aria-expanded')).toBe('true')
  await screen.findByRole('heading', { name: 'No dataset loaded' })
})

test('redirects the workspace index and provides recovery for unknown routes', () => {
  const index = renderApp('/workspace')
  expect(screen.getByRole('heading', { name: 'Overview' })).toBeTruthy()
  index.unmount()
  renderApp('/workspace/missing')
  expect(screen.getByRole('heading', { name: 'Page not found' })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Back to Home' }).getAttribute('href')).toBe('/')
})

test('checks the API and displays its successful response', async () => {
  renderApp()
  expect(screen.getByText('Connecting…')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Retry connection' })).toBeNull()
  expect(await screen.findByText('Workspace connected')).toBeTruthy()
  expect(fetch).toHaveBeenCalledWith('/api/v1/health', expect.objectContaining({ cache: 'no-store' }))
})

test('reports a network failure and can retry', async () => {
  vi.mocked(fetch).mockRejectedValueOnce(new TypeError('Network error'))
  renderApp()
  expect(await screen.findByText(/Connection unavailable/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Retry connection' }))
  expect(await screen.findByText('Workspace connected')).toBeTruthy()
})

test.each([
  Response.json({ status: 'ok' }, { status: 503 }),
  Response.json({ status: 'unexpected' }),
  new Response('<html></html>'),
])('reports an invalid health response as unavailable', async response => {
  vi.mocked(fetch).mockResolvedValueOnce(response)
  renderApp()
  expect(await screen.findByText(/Connection unavailable/)).toBeTruthy()
})

test('shows configured hosted caps and rejects a file above the upload limit', async () => {
  const config = document.createElement('meta')
  config.name = 'refyn-hosted'
  config.content = JSON.stringify({ upload: 4, rows: 25000, columns: 50, cells: 500000 })
  document.head.append(config)
  try {
    renderApp()
    expect(screen.getByRole('region', { name: 'Drop your dataset here' }).textContent).toContain('Up to 4 B')
    expect(screen.getByText('Export your results before leaving.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Temporary workspace & privacy' }))
    const dialog = screen.getByRole('dialog', { name: 'Temporary workspace' })
    expect(dialog.textContent).toContain(`${(25_000).toLocaleString()} rows, 50 columns and ${(500_000).toLocaleString()} cells`)
    fireEvent.keyDown(dialog, { key: 'Escape' })
    const input = screen.getByLabelText('Choose a dataset file')
    fireEvent.change(input, { target: { files: [new File(['abcde'], 'large.csv')] } })
    expect(screen.getByText('Choose a file up to 4 B.')).toBeTruthy()
    await screen.findByText('Workspace connected')
  } finally {
    config.remove()
  }
})
