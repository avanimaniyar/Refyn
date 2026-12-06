import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, test } from 'vitest'
import { StructureConfiguration, structuralDefaults, structuralError } from './StructureConfiguration'
import type { ExplorerColumn } from './api/exploration'
import type { Parameters, Preview } from './api/transformations'
import { TransformationReview } from './TransformationReview'

const columns: ExplorerColumn[] = [
  { id: 'a', name: 'Quantity', logical_type: 'integer', storage_dtype: 'object' },
  { id: 'b', name: 'Region', logical_type: 'categorical', storage_dtype: 'object' },
  { id: 'c', name: 'Order date', logical_type: 'date', storage_dtype: 'object' },
]
function Fixture({ operation }: { operation: string }) {
  const [params, setParams] = useState<Parameters>(() => structuralDefaults(operation, columns))
  return <>
    <StructureConfiguration operation={operation} columns={columns} params={params} change={setParams} disabled={false} />
    <output aria-label="Configuration">{JSON.stringify(params)}</output>
  </>
}
const configuration = () => JSON.parse(screen.getByLabelText('Configuration').textContent ?? '')
function select(label: string, value: string) {
  fireEvent.change(screen.getByRole('combobox', { name: label }), { target: { value } })
}
afterEach(cleanup)

test('selects several columns and applies search only to the chooser', () => {
  render(<Fixture operation="drop_columns" />)
  fireEvent.click(screen.getByRole('checkbox', { name: 'Quantity · integer' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Find columns' }), { target: { value: 'region' } })
  fireEvent.click(screen.getByRole('button', { name: 'Select filtered columns' }))
  expect(configuration()).toEqual({ column_ids: ['a', 'b'] })
  expect(screen.getByText('2 of 3 columns selected')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
  expect(configuration()).toEqual({ column_ids: [] })
  expect(structuralError('drop_columns', { column_ids: ['a','b','c'] }, columns)).toBe('At least one column must remain.')
})

test('moves columns through focusable controls and native drag ordering', () => {
  render(<Fixture operation="reorder_columns" />)
  const move = screen.getByRole('button', { name: 'Move Region up' })
  move.focus()
  expect(document.activeElement).toBe(move)
  fireEvent.click(move)
  expect(configuration().column_ids).toEqual(['b', 'a', 'c'])
  const list = screen.getByRole('list', { name: 'Candidate column order' })
  const items = within(list).getAllByRole('listitem')
  const grip = items[2].querySelector('[draggable]')
  expect(grip).toBeTruthy()
  fireEvent.dragStart(grip!, { dataTransfer: { effectAllowed: '', setData: () => {} } })
  fireEvent.drop(items[0])
  expect(configuration().column_ids).toEqual(['c', 'b', 'a'])
})

test('builds typed conditions, changes AND to OR, and removes a condition', () => {
  render(<Fixture operation="filter_rows" />)
  select('Filter action', 'keep')
  select('Match conditions', 'or')
  fireEvent.click(screen.getByRole('button', { name: 'Add condition' }))
  select('Column for condition 1', 'a')
  expect(screen.queryByRole('option', { name: 'Contains' })).toBeNull()
  select('Operator for condition 1', 'greater_or_equal')
  expect(structuralError('filter_rows', configuration(), columns)).toContain('Complete')
  fireEvent.change(screen.getByRole('textbox', { name: 'Value for condition 1' }), { target: { value: '10' } })
  fireEvent.click(screen.getByRole('button', { name: 'Add condition' }))
  select('Column for condition 2', 'b')
  select('Operator for condition 2', 'is_missing')
  expect(screen.queryByRole('textbox', { name: 'Value for condition 2' })).toBeNull()
  expect(configuration().combine).toBe('or')
  expect(structuralError('filter_rows', configuration(), columns)).toBeUndefined()
  fireEvent.click(screen.getByRole('button', { name: 'Remove condition 2' }))
  expect(configuration().conditions).toHaveLength(1)
})

test('sets per-key direction, missing placement and priority without duplicate columns', () => {
  render(<Fixture operation="sort_rows" />)
  fireEvent.click(screen.getByRole('button', { name: 'Add sort key' }))
  select('Column for sort key 1', 'a')
  select('Direction for sort key 1', 'desc')
  select('Missing values for sort key 1', 'first')
  fireEvent.click(screen.getByRole('button', { name: 'Add sort key' }))
  const second = screen.getByRole('combobox', { name: 'Column for sort key 2' })
  expect(within(second).getByRole<HTMLOptionElement>('option', { name: 'Quantity · integer' }).disabled).toBe(true)
  select('Column for sort key 2', 'b')
  fireEvent.click(screen.getByRole('button', { name: 'Move sort key 2 up' }))
  expect(configuration().keys).toEqual([
    { column_id: 'b', direction: 'asc', missing: 'last' },
    { column_id: 'a', direction: 'desc', missing: 'first' },
  ])
})

test('reviews actual removed columns and warns that the new version loses them', () => {
  const preview = {
    operation: { id: 'drop_columns', category: 'transform', name: 'Drop columns' },
    base_version: { number: 'V01' }, parameters: { column_ids: ['b'] }, expires_at: new Date().toISOString(),
    changes: { before: { rows: 10, columns: 3 }, after: { rows: 10, columns: 2 }, removed_columns: 1 },
    warnings: ['Removed columns will be absent from the resulting active version.'],
    summary: { 'Columns removed': 1, 'Column layout': [{ Column: 'Region', Type: 'categorical', Before: 2, After: null }] },
    has_changes: true, examples: [],
  } as unknown as Preview
  render(<TransformationReview preview={preview} busy={false} matches={false} expired={false}
    columns={columns} apply={() => {}} discard={() => {}} />)
  expect(screen.getByText('Removed columns will be absent from the resulting active version.').getAttribute('data-tone')).toBe('warning')
  expect(within(screen.getByRole('table', { name: 'Column layout' })).getByRole('cell', { name: 'Removed' })).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Apply operation' }).disabled).toBe(true)
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Discard preview' }).disabled).toBe(false)
})
