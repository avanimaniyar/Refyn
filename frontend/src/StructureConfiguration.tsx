import { useRef, useState } from 'react'
import type { ExplorerColumn } from './api/exploration'
import type { Parameters, StructuralLimits } from './api/transformations'
import { Button, Checkbox, Input, Select } from './ui/controls'

type Condition = { column_id: string; operator: string; value?: string }
type SortKey = { column_id: string; direction: 'asc' | 'desc'; missing: 'first' | 'last' }
const blankCondition: Condition = { column_id: '', operator: '' }
const blankKey: SortKey = { column_id: '', direction: 'asc', missing: 'last' }
const defaultLimits = { filter_conditions: 8, sort_keys: 5 }
const operatorLabels: Record<string, string> = {
  equals: 'Equals', not_equals: 'Not equals', contains: 'Contains',
  greater_than: 'Greater than', greater_or_equal: 'Greater than or equal to',
  less_than: 'Less than', less_or_equal: 'Less than or equal to',
  is_missing: 'Is missing', is_not_missing: 'Is not missing',
}
const needsValue = (operator: string) => operator !== 'is_missing' && operator !== 'is_not_missing'

function operators(column: ExplorerColumn) {
  const { logical_type: kind } = column
  const ordered = ['integer', 'decimal', 'date', 'datetime'].includes(kind)
  return Object.keys(operatorLabels).filter(operator => operator.startsWith('greater') || operator.startsWith('less')
    ? ordered : operator === 'contains' ? !ordered && kind !== 'boolean' : true)
}

function hint(column: ExplorerColumn | undefined) {
  if (column?.logical_type === 'boolean') return 'true or false'
  if (column?.logical_type === 'date') return 'YYYY-MM-DD'
  if (column?.logical_type === 'datetime') return 'ISO timestamp'
  if (column?.logical_type === 'integer' || column?.logical_type === 'decimal') return 'Number'
  return 'Stored text'
}

export function structuralDefaults(operation: string, columns: ExplorerColumn[]): Parameters {
  if (operation === 'reorder_columns') return { column_ids: columns.map(column => column.id) }
  if (operation === 'filter_rows') return { conditions: [], combine: 'and', action: '' }
  if (operation === 'sort_rows') return { keys: [] }
  return {}
}

export function structuralError(operation: string, params: Parameters, columns: ExplorerColumn[]): string | undefined {
  if (operation === 'drop_columns' || operation === 'select_columns') {
    const count = (params.column_ids as string[] | undefined)?.length ?? 0
    if (!count) return 'Select at least one column.'
    if (operation === 'drop_columns' && count === columns.length) return 'At least one column must remain.'
  }
  if (operation === 'filter_rows') {
    const conditions = (params.conditions ?? []) as Condition[]
    if (!params.action || !conditions.length) return 'Choose a filter action and add at least one condition.'
    if (conditions.some(item => {
      const column = columns.find(candidate => candidate.id === item.column_id)
      if (!column || !operators(column).includes(item.operator)) return true
      if (!needsValue(item.operator)) return false
      const typed = ['integer', 'decimal', 'date', 'datetime', 'boolean'].includes(column.logical_type)
      return item.value === undefined || (typed ? !item.value.trim() : item.operator === 'contains' && !item.value)
    })) {
      return 'Complete the column, operator and value for each condition.'
    }
  }
  if (operation === 'sort_rows') {
    const keys = (params.keys ?? []) as SortKey[]
    if (!keys.length || keys.some(key => !key.column_id)) return 'Select a column for every sort key.'
  }
}

function moved<T>(items: T[], from: number, to: number): T[] {
  const copy = [...items]
  const [item] = copy.splice(from, 1)
  copy.splice(to, 0, item)
  return copy
}

function MoveButtons({ label, index, length, move }: {
  label: string; index: number; length: number; move: (next: number) => void
}) {
  return <div className="transform-actions">
    <Button variant="outline" aria-label={`Move ${label} up`} disabled={index === 0} onClick={() => move(index - 1)}>Up</Button>
    <Button variant="outline" aria-label={`Move ${label} down`} disabled={index === length - 1} onClick={() => move(index + 1)}>Down</Button>
  </div>
}

function ColumnSelection({ columns, selected, set, drop }: {
  columns: ExplorerColumn[]; selected: string[]; set: (ids: string[]) => void; drop: boolean
}) {
  const [search, setSearch] = useState('')
  const visible = columns.filter(column => column.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()))
  const visibleIds = visible.map(column => column.id)
  return <>
    <p className="clean-help">{drop
      ? 'Selected columns will be absent from the candidate. Earlier versions keep their columns.'
      : 'Only selected columns remain in the candidate. Explorer column visibility affects the view only.'}</p>
    <Input label="Find columns" value={search} onChange={event => setSearch(event.target.value)} />
    <div className="transform-actions">
      <Button variant="outline" disabled={!visibleIds.length || visibleIds.every(id => selected.includes(id))}
        onClick={() => set([...new Set([...selected, ...visibleIds])])}>{search.trim() ? 'Select filtered columns' : 'Select all columns'}</Button>
      <Button variant="outline" disabled={!selected.length} onClick={() => set([])}>Clear selection</Button>
    </div>
    <p role="status">{selected.length} of {columns.length} {columns.length === 1 ? 'column' : 'columns'} selected</p>
    <fieldset className="clean-options structural-options"><legend>{drop ? 'Columns to drop' : 'Columns to keep'}</legend>
      {visible.map(column => <Checkbox key={column.id} label={`${column.name} · ${column.logical_type}`}
        checked={selected.includes(column.id)}
        onChange={() => set(selected.includes(column.id) ? selected.filter(id => id !== column.id) : [...selected, column.id])} />)}
      {!visible.length && <p>No columns match.</p>}
    </fieldset>
  </>
}

function ColumnOrder({ order, columns, set }: { order: string[]; columns: ExplorerColumn[]; set: (order: string[]) => void }) {
  const dragged = useRef<string | null>(null)
  return <>
    <p className="clean-help">Drag columns or use Up and Down. Stored values and row identities are preserved.</p>
    <ol className="structural-order structural-options" aria-label="Candidate column order">
      {order.map((id, index) => {
        const column = columns.find(item => item.id === id)
        if (!column) return null
        return <li key={id} className="structural-order-item"
          onDragOver={event => { if (dragged.current) event.preventDefault() }}
          onDrop={event => {
            if (!dragged.current) return
            event.preventDefault()
            const from = order.indexOf(dragged.current)
            dragged.current = null
            if (from >= 0 && from !== index) set(moved(order, from, index))
          }}>
          <span><span className="structural-grip" draggable aria-hidden="true"
            onDragStart={event => { dragged.current = id; event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', 'Refyn column') }}
            onDragEnd={() => { dragged.current = null }}>⠿</span> <strong>{index + 1}. {column.name}</strong><small>{column.logical_type}</small></span>
          <MoveButtons label={column.name} index={index} length={order.length} move={next => set(moved(order, index, next))} />
        </li>
      })}
    </ol>
  </>
}

type BuilderProps = { columns: ExplorerColumn[]; params: Parameters; change: (params: Parameters) => void; limits: StructuralLimits }
function FilterBuilder({ columns, params, change, limits }: BuilderProps) {
  const conditions = (params.conditions ?? []) as Condition[]
  const patch = (value: Parameters) => change({ ...params, ...value })
  const edit = (index: number, next: Condition) => patch({ conditions: conditions.map((item, i) => i === index ? next : item) })
  return <>
    <p className="clean-help">This filter changes the active dataset. Rows excluded by the rule remain available in earlier versions.</p>
    <Select label="Filter action" value={String(params.action ?? '')} onChange={event => patch({ action: event.target.value })}>
      <option value="">Choose an action</option><option value="keep">Keep matching rows</option><option value="remove">Remove matching rows</option>
    </Select>
    <Select label="Match conditions" value={String(params.combine ?? 'and')} onChange={event => patch({ combine: event.target.value })}>
      <option value="and">All conditions (AND)</option><option value="or">Any condition (OR)</option>
    </Select>
    {conditions.map((item, index) => {
      const column = columns.find(candidate => candidate.id === item.column_id)
      const ordinal = index + 1
      return <fieldset className="structural-condition clean-fields" key={index}><legend>Condition {ordinal}</legend>
        <Select label={`Column for condition ${ordinal}`} value={item.column_id}
          onChange={event => edit(index, { column_id: event.target.value, operator: '' })}>
          <option value="">Choose a column</option>
          {columns.map(field => <option key={field.id} value={field.id}>{field.name} · {field.logical_type}</option>)}
        </Select>
        <Select label={`Operator for condition ${ordinal}`} value={item.operator} disabled={!column}
          onChange={event => {
            const operator = event.target.value
            edit(index, { column_id: item.column_id, operator, ...(operator && needsValue(operator) ? { value: '' } : {}) })
          }}>
          <option value="">Choose an operator</option>
          {column && operators(column).map(operator => <option key={operator} value={operator}>{operatorLabels[operator]}</option>)}
        </Select>
        {!!item.operator && needsValue(item.operator) &&
          <Input label={`Value for condition ${ordinal}`} placeholder={hint(column)} maxLength={128}
            value={item.value ?? ''} onChange={event => edit(index, { ...item, value: event.target.value })} />}
        <Button variant="quiet" onClick={() => patch({ conditions: conditions.filter((_, i) => i !== index) })}>Remove condition {ordinal}</Button>
      </fieldset>
    })}
    <Button variant="outline" disabled={conditions.length >= limits.filter_conditions}
      onClick={() => patch({ conditions: [...conditions, blankCondition] })}>Add condition</Button>
    {conditions.some(item => item.column_id && item.operator) && <p className="clean-help">
      {params.action === 'keep' ? 'Keep matches' : params.action === 'remove' ? 'Remove matches' : 'Choose an action'}
      {' · '}{conditions.filter(item => item.column_id && item.operator).map(item =>
        [columns.find(column => column.id === item.column_id)?.name, operatorLabels[item.operator],
          needsValue(item.operator) ? JSON.stringify(item.value ?? '') : ''].filter(Boolean).join(' ')
      ).join(params.combine === 'or' ? ' OR ' : ' AND ')}
    </p>}
  </>
}

function SortBuilder({ columns, params, change, limits }: BuilderProps) {
  const keys = (params.keys ?? []) as SortKey[]
  const edit = (index: number, next: SortKey) => change({ keys: keys.map((item, i) => i === index ? next : item) })
  return <>
    <p className="clean-help">The first key has highest priority. Subsequent keys break ties. Future forward and backward fill will use the committed order.</p>
    {keys.map((key, index) => {
      const ordinal = index + 1
      return <fieldset key={index} className="structural-condition clean-fields"><legend>Sort key {ordinal}</legend>
        <Select label={`Column for sort key ${ordinal}`} value={key.column_id} onChange={event => edit(index, { ...key, column_id: event.target.value })}>
          <option value="">Choose a column</option>
          {columns.map(column => <option key={column.id} value={column.id}
            disabled={keys.some((other, i) => i !== index && other.column_id === column.id)}>{column.name} · {column.logical_type}</option>)}
        </Select>
        <Select label={`Direction for sort key ${ordinal}`} value={key.direction} onChange={event => edit(index, { ...key, direction: event.target.value as SortKey['direction'] })}>
          <option value="asc">Ascending</option><option value="desc">Descending</option>
        </Select>
        <Select label={`Missing values for sort key ${ordinal}`} value={key.missing} onChange={event => edit(index, { ...key, missing: event.target.value as SortKey['missing'] })}>
          <option value="first">First</option><option value="last">Last</option>
        </Select>
        <MoveButtons label={`sort key ${ordinal}`} index={index} length={keys.length}
          move={next => change({ keys: moved(keys, index, next) })} />
        <Button variant="quiet" onClick={() => change({ keys: keys.filter((_, i) => i !== index) })}>Remove sort key {ordinal}</Button>
      </fieldset>
    })}
    <Button variant="outline" disabled={keys.length >= Math.min(limits.sort_keys, columns.length)}
      onClick={() => change({ keys: [...keys, blankKey] })}>Add sort key</Button>
  </>
}

export function StructureConfiguration({ operation, columns, params, change, disabled, limits = defaultLimits }: {
  operation: string; columns: ExplorerColumn[]; params: Parameters; change: (params: Parameters) => void
  disabled: boolean; limits?: StructuralLimits
}) {
  const ids = (params.column_ids ?? []) as string[]
  const set = (column_ids: string[]) => change({ column_ids })
  return <fieldset disabled={disabled} className="clean-fields">
    {operation === 'drop_columns' || operation === 'select_columns'
      ? <ColumnSelection columns={columns} selected={ids} set={set} drop={operation === 'drop_columns'} />
      : operation === 'reorder_columns' ? <ColumnOrder columns={columns} order={ids} set={set} />
      : operation === 'filter_rows' ? <FilterBuilder columns={columns} params={params} change={change} limits={limits} />
      : <SortBuilder columns={columns} params={params} change={change} limits={limits} />}
  </fieldset>
}
