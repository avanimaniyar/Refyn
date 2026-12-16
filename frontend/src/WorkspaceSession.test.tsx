import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import type { WorkspaceSession } from './api/imports'

const session: WorkspaceSession = {
  status: 'active',
  session: {
    created_at: '2026-09-15T10:00:00Z',
    last_activity_at: '2026-09-15T10:00:00Z',
    idle_expires_at: '2026-09-15T12:00:00Z',
    absolute_expires_at: '2026-09-16T10:00:00Z',
  },
  dataset: {
    id: 'dataset', initial_version_id: 'original', expires_at: '2026-09-15T12:00:00Z',
    filename: 'temporary.csv', format: 'csv', size_bytes: 42, row_count: 3, column_count: 1,
    options: { delimiter: ',', encoding: 'utf-8-sig', sheet: null, header_row: 1 },
    columns: [{ name: 'values', logical_type: 'integer', storage_dtype: 'object' }], warnings: [],
    original_version: {
      id: 'original', number: 'V01', parent_version_id: null, created_at: '2026-09-15T10:00:00Z',
      row_count: 3, column_count: 1,
    },
    active_version: {
      id: 'current', number: 'V02', parent_version_id: 'original', created_at: '2026-09-15T10:01:00Z',
      row_count: 2, column_count: 1,
    },
  },
}

function setup(handler: (init?: RequestInit) => Promise<Response> | Response) {
  const fetcher = vi.fn((_path: string, init?: RequestInit) => Promise.resolve(handler(init)))
  vi.stubGlobal('fetch', fetcher)
  render(<MemoryRouter initialEntries={['/workspace/overview']}><App /></MemoryRouter>)
  return fetcher
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('shows the server-provided active version and original status on recovery', async () => {
  setup(() => Response.json(session))
  expect(await screen.findByRole('heading', { name: 'temporary.csv' })).toBeTruthy()
  expect(screen.getByText('V02')).toBeTruthy()
  expect(screen.getByText('Preserved')).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Undo' }).disabled).toBe(true)
})

test('looks up an expired session and directs the user to a new import', async () => {
  setup(() => Response.json({ dataset: null, session: null, status: 'expired' }))
  expect(await screen.findByRole('heading', { name: 'Workspace expired' })).toBeTruthy()
  expect(screen.getByText(/Import your original file or a previous export/)).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Start a new import' }).getAttribute('href')).toBe('/')
  expect(screen.queryByRole('button', { name: 'End workspace' })).toBeNull()
})

test('requires confirmation to end the workspace and clears the displayed dataset on success', async () => {
  const fetcher = setup(init => init?.method === 'DELETE' ? new Response(null, { status: 204 }) : Response.json(session))
  fireEvent.click(await screen.findByRole('button', { name: 'End workspace' }))
  const dialog = screen.getByRole('dialog', { name: 'End workspace?' })
  expect(dialog.textContent).toContain('temporarily stored datasets, versions, and pending previews')
  fireEvent.click(within(dialog).getByRole('button', { name: 'Keep workspace' }))
  expect(fetcher.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: 'End workspace' }))
  fireEvent.click(screen.getByRole('button', { name: 'End workspace and delete data' }))
  expect(await screen.findByRole('heading', { name: 'No dataset loaded' })).toBeTruthy()
  expect(fetcher).toHaveBeenCalledWith('/api/v1/sessions/current',
    expect.objectContaining({ method: 'DELETE', headers: { 'X-Refyn-Import': '1' } }))
})

test('can recover when the backend connection initially fails', async () => {
  let calls = 0
  setup(() => ++calls === 1 ? Promise.reject(new Error('Offline')) : Response.json(session))
  expect(await screen.findByRole('heading', { name: 'Workspace unavailable' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Retry workspace' }))
  expect(await screen.findByRole('heading', { name: 'temporary.csv' })).toBeTruthy()
})

test('starts with collapsed navigation on narrow viewports and keeps workspace controls accessible', async () => {
  vi.stubGlobal('matchMedia', vi.fn(() => ({
    matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  })))
  setup(() => Response.json(session))
  const toggle = screen.getByRole('button', { name: 'Expand sidebar' })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  expect(await screen.findByRole('button', { name: 'End workspace' })).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Data Quality' })).toBeTruthy()
  fireEvent.click(toggle)
  expect(screen.getByRole('button', { name: 'Collapse sidebar' }).getAttribute('aria-expanded')).toBe('true')
})

test('switching datasets ignores a late workspace response and invalidates reviewed mappings', async () => {
  const next = { ...session, dataset: { ...session.dataset!, id: 'second', filename: 'second.csv',
    active_version: { ...session.dataset!.active_version, id: 'other' } } }
  let switched = false
  let late: ((value: Response) => void) | undefined
  let count = 0
  vi.stubGlobal('fetch', vi.fn((path: string, init?: RequestInit) => {
    if (path.endsWith('sessions/current')) {
      if (++count === 2) return new Promise<Response>(resolve => { late = resolve })
      return Promise.resolve(Response.json(switched ? next : session))
    }
    if (path.endsWith('catalog')) {
      if (init?.method === 'POST') {
        switched = JSON.parse(String(init.body)).target === 'second'
        return Promise.resolve(new Response(null, { status: 204 }))
      }
      return Promise.resolve(Response.json([session.dataset!, next.dataset].map(d => ({
        id: d.id, version: d.active_version.id, name: d.filename, rows: 2, columns: ['id','name'],
      }))))
    }
    if (path.endsWith('relations')) return Promise.resolve(Response.json({
      rows: 2, columns: 4, bytes: 180, compatibility: [], issues: [], expansion: true,
    }))
    return Promise.resolve(Response.json({}))
  }))
  render(<MemoryRouter initialEntries={['/workspace/overview']}><App /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: 'Datasets' }))
  const combine = await screen.findByText('Combine datasets')
  expect(combine.closest('details')?.open).toBe(false)
  fireEvent.click(combine)
  expect(combine.closest('details')?.open).toBe(true)
  fireEvent.click(await screen.findByRole('button', { name: 'Review result' }))
  expect(await screen.findByText(/Many-to-many expansion/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Right column 1'), { target: { value: '1' } })
  expect(screen.queryByText('Create dataset')).toBeNull()
  fireEvent.focus(window)
  fireEvent.change(screen.getByLabelText('Active dataset'), { target: { value: 'second' } })
  expect(await screen.findByRole('heading', { name: 'second.csv' })).toBeTruthy()
  expect(late).toBeDefined()
  late!(Response.json(session))
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(screen.queryByRole('heading', { name: 'temporary.csv' })).toBeNull()
})
