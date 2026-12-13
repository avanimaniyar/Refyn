import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { PreparationFields } from './PreparationFields'
import { SuggestionsPanel, ValidationPanel } from './QualityTools'
import type { Parameters } from './api/transformations'

const columns = ['x', 'region'].map(name => ({ id: name, name, logical_type: 'text' as const, storage_dtype: 'object' }))
const target = { dataset_id: 'synthetic', version_id: 'base' }
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function Fields({ group }: { group: boolean }) {
  const [params, setParams] = useState<Parameters>({ column_id: 'x' })
  return <><PreparationFields group={group} params={params} columns={columns} change={setParams} disabled={false} />
    <output>{JSON.stringify(params)}</output></>
}

test('group fills require explicit grouping and default to leaving gaps', () => {
  render(<Fields group />)
  fireEvent.change(screen.getByLabelText('Method'), { target: { value: 'mode' } })
  fireEvent.click(screen.getByLabelText('region'))
  expect(JSON.parse(screen.getByRole('status').textContent!)).toMatchObject({
    groups: ['region'], minimum: 2, fallback: 'leave', missing_keys: 'leave',
  })
})

test('switching feature family clears earlier operands', () => {
  render(<Fields group={false} />)
  fireEvent.change(screen.getByLabelText('Method'), { target: { value: 'divide' } })
  fireEvent.change(screen.getByLabelText('Numerical constant'), { target: { value: '3' } })
  fireEvent.change(screen.getByLabelText('Method'), { target: { value: 'standard' } })
  expect(screen.getByRole('status').textContent).not.toContain('constant')
  expect(screen.getByRole<HTMLInputElement>('checkbox').checked).toBe(false)
})

test('suggestions require individual approval', async () => {
  const change = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...target, considered: 2, distinct: 2,
    suggestions: [{ source: 'east', canonical: 'East', similarity: 1, frequency: 2, count: 1 }] })))
  render(<SuggestionsPanel target={target} column="region" mappings={[]} change={change} />)
  fireEvent.click(screen.getByText('Suggest similar labels'))
  fireEvent.click(screen.getByText('Compare labels'))
  const checkbox = await screen.findByRole('checkbox')
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(checkbox)
  expect(change).toHaveBeenCalledWith([{ source_text: 'east', target: { kind: 'text', value: 'East' } }])
})

test('custom violations display separately and disappear after an edit', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ ...target, rule: { column: 'x', kind: 'required' },
    checked: 2, skipped: 0, violations: 1, page: 1, evidence: [{ row_id: 'row', position: 2, value: { text: null } }] })))
  render(<ValidationPanel target={target} columns={columns} />)
  fireEvent.click(screen.getByText('Custom validation'))
  fireEvent.click(screen.getByText('Run check'))
  await screen.findByText(/Row 2/)
  fireEvent.change(screen.getByLabelText('Check'), { target: { value: 'range' } })
  expect(screen.queryByText(/Row 2/)).toBeNull()
})
