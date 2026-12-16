import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, test, vi } from 'vitest'
import type { Dataset } from '../api/imports'
import Workspace from './Workspace'

const columns = [{name:'outcome',type:'text',role:'category'},{name:'cost',type:'integer',role:'measurement'}]
const version={id:'v',number:'V01',rows:4,columns}
const first={id:'a',name:'A',current:'v',versions:[version]}
const second={id:'b',name:'B',current:'w',versions:[{...version,id:'w'}]}
const dataset={id:'a',active_version:{id:'v'}} as Dataset

function setup(ml:boolean,report:object,one=false) {
  const calls:object[]=[]
  const refresh=vi.fn()
  vi.stubGlobal('fetch',vi.fn(async (path:string,init:RequestInit) => {
    if (path.endsWith('catalog')) return Response.json({stamp:'s',active:'a',datasets:one?[first]:[first,second]})
    calls.push(JSON.parse(String(init.body)))
    return Response.json({configuration:{stamp:'s'},report})
  }))
  render(<MemoryRouter><Workspace dataset={dataset} ml={ml} refresh={refresh}/></MemoryRouter>)
  return calls
}
afterEach(()=>{cleanup();vi.unstubAllGlobals()})

test('requires predictors distinct from target and clears evidence after edits', async()=>{
  const calls=setup(true,{rows:4,target:'outcome',usable:4,target_missing:0,features:[],quality_findings:0,
    duplicate_excess:0,conflicting_patterns:0,vif:{reason:'No numeric features'},correlations:[],distribution:[],group_count:0,
    splits:['Try stratification'],findings:[]})
  const run=await screen.findByRole<HTMLButtonElement>('button',{name:'Assess readiness'})
  expect(run.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('Target'),{target:{value:'0'}})
  expect(screen.getByRole<HTMLInputElement>('checkbox',{name:/outcome/}).disabled).toBe(true)
  fireEvent.click(screen.getByRole('checkbox',{name:/cost/}))
  expect(screen.getByRole('heading', {name:/1 selected .* 1 available .* maximum 24/})).toBeTruthy()
  fireEvent.click(run)
  expect(await screen.findByText('Try stratification')).toBeTruthy()
  expect(calls[0]).toMatchObject({features:[1],target:0,stamp:'s',left:{dataset:'a',version:'v'}})
  fireEvent.change(screen.getByLabelText('Prediction task'),{target:{value:'regression'}})
  expect(screen.queryByText('Try stratification')).toBeNull()
})

test('requires a second dataset',async()=>{
  setup(false,{},true)
  expect(await screen.findByText('Choose a second dataset')).toBeTruthy()
})

test('maps keys by retained pair position and prevents ambiguous mapping',async()=>{
  const calls=setup(false,{left:{rows:4,columns:2},right:{rows:4,columns:2},added:[],removed:[],columns:[]})
  const mapping=await screen.findByLabelText(/outcome · text/)
  const run=screen.getByRole<HTMLButtonElement>('button',{name:'Compare versions'})
  fireEvent.change(mapping,{target:{value:'1'}})
  expect(run.disabled).toBe(true)
  fireEvent.change(mapping,{target:{value:'-1'}})
  fireEvent.click(screen.getByLabelText('Key cost'))
  fireEvent.click(run)
  await screen.findByText('Comparison findings')
  expect(calls[0]).toMatchObject({pairs:[[1,1]],keys:[0],right:{dataset:'b',version:'w'}})
})
