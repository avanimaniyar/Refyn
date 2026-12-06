import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { ExportWorkspace } from './ExportWorkspace'
import type { Dataset } from './api/imports'

const original = { id: 'first', number: 'V01', parent_version_id: null, created_at: '', row_count: 3, column_count: 2 }
const active = { ...original, id: 'second', number: 'V02', parent_version_id: 'first', row_count: 2 }
const dataset = { id: 'dataset', filename: 'sample.csv', original_version: original, active_version: active, history_revision: 1 } as Dataset

function fixture(artifact?: (url: string) => Response | Promise<Response>) {
  const request = vi.fn((url: string) => {
    if (url.includes('/exports?')) {
      const version = url.includes('version_id=first') ? original : active
      return Promise.resolve(Response.json({ dataset: { ...dataset, active_version: version }, versions: [original, active],
        quality_score: null, xlsx_available: true, replay_unsupported: [],
        warnings: { csv: ['Spreadsheet protection is enabled.'], json: ['Exact decimals require a capable reader.'], history: [], replay: [] },
      }))
    }
    return Promise.resolve(artifact?.(url) ?? new Response('safe content', {
      headers: { 'Content-Disposition': 'attachment; filename="refyn-sample-V01.json"' },
    }))
  })
  vi.stubGlobal('fetch', request)
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe('refyn-sample-V01.json')
  })
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = vi.fn(() => 'blob:fixture')
    static revokeObjectURL = vi.fn()
  })
  render(<ExportWorkspace dataset={dataset} refresh={vi.fn()} />)
  return { request, click }
}

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

test('downloads the explicitly selected retained version with its own options', async () => {
  const { request, click } = fixture()
  expect(await screen.findByText('Spreadsheet protection is enabled.')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Version to export'), { target: { value: 'first' } })
  fireEvent.change(screen.getByLabelText('File format'), { target: { value: 'json' } })
  fireEvent.click(screen.getByLabelText('Pretty-print JSON'))
  await waitFor(() => expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Download JSON records' }).disabled).toBe(false))
  fireEvent.click(screen.getByRole('button', { name: 'Download JSON records' }))
  expect(await screen.findByText('Download initiated for V01 dataset.')).toBeTruthy()
  expect(click).toHaveBeenCalledOnce()
  expect(request.mock.calls.at(-1)?.[0]).toMatch(/version_id=first&format=json&pretty=true/)
})

test('blocks conflicting actions while waiting and reports a download error', async () => {
  let resolve!: (response: Response) => void
  const { click } = fixture(() => new Promise(done => { resolve = done }))
  await screen.findByText('Spreadsheet protection is enabled.')
  fireEvent.click(screen.getByRole('button', { name: 'Download HTML quality report' }))
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Download CSV' }).disabled).toBe(true)
  expect(screen.queryByText(/Download initiated/)).toBeNull()
  resolve(Response.json({ error: { message: 'Read capacity is busy.' } }, { status: 429 }))
  expect((await screen.findByRole('alert')).textContent).toContain('Read capacity is busy.')
  expect(click).not.toHaveBeenCalled()
})
