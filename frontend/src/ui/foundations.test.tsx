import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { Checkbox, Input, Radio, Select, Tab, TabList, TabPanel, Tabs } from './controls'
import { Table } from './presentation'

afterEach(cleanup)

test('labels native form controls and retains their browser behavior', () => {
  render(<>
    <Input label="Column name" defaultValue="Region" />
    <Select label="Order" defaultValue="ascending"><option value="ascending">Ascending</option></Select>
    <Checkbox label="Include missing values" />
    <fieldset>
      <legend>Preview scope</legend>
      <Radio label="Current" name="scope" defaultChecked />
      <Radio label="Original" name="scope" />
    </fieldset>
  </>)
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Column name' }).value).toBe('Region')
  expect(screen.getByRole<HTMLSelectElement>('combobox', { name: 'Order' }).value).toBe('ascending')
  const checkbox = screen.getByRole<HTMLInputElement>('checkbox', { name: 'Include missing values' })
  fireEvent.click(checkbox)
  expect(checkbox.checked).toBe(true)
  fireEvent.click(screen.getByRole('radio', { name: 'Original' }))
  expect(screen.getByRole<HTMLInputElement>('radio', { name: 'Current' }).checked).toBe(false)
})

test('shows the active tab panel and exposes a titled semantic table', () => {
  render(<Tabs defaultValue="schema">
    <TabList aria-label="Preview"><Tab value="schema">Schema</Tab><Tab value="rows">Rows</Tab></TabList>
    <TabPanel value="schema">Column types</TabPanel>
    <TabPanel value="rows"><Table caption="Preview rows"><thead><tr><th scope="col">Region</th></tr></thead></Table></TabPanel>
  </Tabs>)
  expect(screen.getByRole('tabpanel', { name: 'Schema' }).textContent).toBe('Column types')
  fireEvent.mouseDown(screen.getByRole('tab', { name: 'Rows' }), { button: 0 })
  expect(screen.getByRole('tab', { name: 'Rows' }).getAttribute('aria-selected')).toBe('true')
  expect(screen.getByRole('table', { name: 'Preview rows' })).toBeTruthy()
})
