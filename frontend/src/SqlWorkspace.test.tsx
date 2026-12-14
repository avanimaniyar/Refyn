import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { SqlWorkspace } from './SqlWorkspace'
import type { Dataset } from './api/imports'

const dataset = { id:'orders', active_version:{id:'v1'} } as Dataset
const schema = {active:'orders',versions:{orders:'v1'},history:[],tables:[
  {id:'orders',name:'Orders',table:'d_orders',version:'V01',columns:[
    {name:'code',logical_type:'text',sql_type:'VARCHAR',warnings:['Identifier retained as text.']},
  ]},
]}
const result = {...schema,columns:['code'],rows:[['001'],[null]],elapsed_ms:12.4,truncated:true,
  history:['select code from d_orders'],csv:'Y29kZQ=='}

function setup(query: () => Promise<Response>) {
  const mock = vi.fn((path: string) => {
    if (path.endsWith('/schema')) return Promise.resolve(Response.json(schema))
    if (path.endsWith('/cancel')) return Promise.resolve(new Response(null,{status:204}))
    return query()
  })
  vi.stubGlobal('fetch',mock)
  const refresh = vi.fn()
  render(<SqlWorkspace dataset={dataset} refresh={refresh}/>)
  return {mock,refresh}
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('shows schema, examples, precision-safe rows, history and truncation',async () => {
  setup(async () => Response.json(result))
  const area = await screen.findByLabelText<HTMLTextAreaElement>('SQL query')
  expect(area.value).toContain('d_orders')
  expect(screen.getByText(/Identifier retained/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Examples'),{target:{value:'1'}})
  expect(area.value).toContain('GROUP BY')
  fireEvent.keyDown(area,{key:'Enter',ctrlKey:true})
  expect(await screen.findByText('001')).toBeTruthy()
  expect(screen.getByText('NULL')).toBeTruthy()
  expect(screen.getByText(/Truncated/)).toBeTruthy()
  expect(screen.getByText(/12.4 ms/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Session history'),{target:{value:'0'}})
  expect(area.value).toBe(result.history[0])
  expect(screen.queryByText('Download CSV')).toBeNull()
})

test('cancel invalidates late responses and uses the original ticket',async () => {
  let done!: (response: Response) => void
  const {mock}=setup(() => new Promise(resolve => { done=resolve }))
  fireEvent.click(await screen.findByText('Run query'))
  fireEvent.click(screen.getByText('Cancel'))
  done(Response.json(result))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('cancelled'))
  expect(screen.queryByText('001')).toBeNull()
  const calls=mock.mock.calls as unknown as [string,RequestInit][]
  const ticket=(part:string) => JSON.parse(String(calls.find(([url])=>url.endsWith(part))![1].body)).request_id
  expect(ticket('/cancel')).toBe(ticket('/run'))
})

test('stale results require a schema refresh',async () => {
  const {refresh}=setup(async () => Response.json({...result,versions:{orders:'v2'}}))
  fireEvent.click(await screen.findByText('Run query'))
  expect(await screen.findByText('Reload schema')).toBeTruthy()
  expect(refresh).toHaveBeenCalled()
  expect(screen.queryByText('001')).toBeNull()
})
