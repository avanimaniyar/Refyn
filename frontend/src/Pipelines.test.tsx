import { afterEach, expect, test, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { Dataset } from './api/imports'
import { Pipelines, WorkflowDownloads } from './Pipelines'

const target = { dataset_id:'demo', version_id:'base' }
const recipe = { inputs:[{ name:'price', logical_type:'decimal' }], rules:[], steps:[], bindings:{}, schema_version:1 }
const project = { project_version:1, evidence:[], recipe }
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('the editor invalidates compatibility after changing or disabling a step', async () => {
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.includes('/workflow')) return Response.json({project,unsupported:[]})
    if (url.includes('/operations')) return Response.json({ ...target, operations:[{ id:'rename_column',name:'Rename',schema_version:1 }], columns:[] })
    if (url.includes('/compatibility')) return Response.json({recipe:JSON.parse(String(init?.body)).parameters, errors:[],warnings:[],lineage:[],columns:1,rows_at_most:2})
    return Response.json(null)
  })
  vi.stubGlobal('fetch',fetch)
  const dataset = { id:'demo', active_version:{id:'base'} } as Dataset
  render(<Pipelines dataset={dataset} gate={{busy:false,begin:()=>vi.fn()}} onCommit={vi.fn()} refresh={vi.fn()} />)
  fireEvent.click(await screen.findByText('Add step'))
  fireEvent.click(screen.getByText('Assess compatibility'))
  await screen.findByText('Confirm and preview pipeline')
  fireEvent.change(screen.getByLabelText('new name'),{ target:{value:'amount'} })
  expect(screen.queryByText('Confirm and preview pipeline')).toBeNull()
  fireEvent.click(screen.getByLabelText('Enable step 1'))
  fireEvent.click(screen.getByText('Assess compatibility'))
  expect((await screen.findByText<HTMLButtonElement>('Confirm and preview pipeline')).disabled).toBe(true)
})

test('unsupported translations leave recipe export available',async () => {
  vi.stubGlobal('fetch',vi.fn(async () => Response.json({project,unsupported:['Step 1 requires exact replay.']})))
  render(<WorkflowDownloads target={target}/>)
  fireEvent.click(screen.getByText('Check workflow exports'))
  await screen.findByText('Step 1 requires exact replay.')
  expect(screen.getByText<HTMLButtonElement>('Download Pandas script').disabled).toBe(true)
  expect(screen.getByText<HTMLButtonElement>('Download recipe').disabled).toBe(false)
})
