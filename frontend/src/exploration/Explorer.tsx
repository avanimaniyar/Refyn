import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ArrowDown, ArrowDownUp, ArrowUp, ChevronLeft, ChevronRight, ListFilter, PanelRightOpen, X } from 'lucide-react'
import { getCell, getRows } from '../api/exploration'
import type { ExplorerColumn, Operator, ViewQuery } from '../api/exploration'
import type { Dataset } from '../api/imports'
import { Button, Checkbox, Dialog, Input, Select } from '../ui/controls'
import { ErrorState, LoadingState, Table } from '../ui/presentation'
import { Inspector, ValueLabel } from './Inspector'
import { count } from './Overview'
import { useResource } from './resources'

const operations: { value: Operator; label: string }[] = [
  { value: 'equals', label: 'Equals' }, { value: 'not_equals', label: 'Not equals' },
  { value: 'contains', label: 'Contains' }, { value: 'greater_than', label: 'Greater than' },
  { value: 'less_than', label: 'Less than' }, { value: 'is_missing', label: 'Is missing' },
  { value: 'is_not_missing', label: 'Is not missing' },
]

const needsValue = (operator: Operator) => operator !== 'is_missing' && operator !== 'is_not_missing'
const numeric = (type: ExplorerColumn['logical_type']) => type === 'integer' || type === 'decimal'
const defaultFilter = { column: '', operator: 'equals' as Operator, value: '' }

type SelectedCell = { rowId: string; column: ExplorerColumn }

function FullCell({ dataset, selected, close, refresh }: {
  dataset: Dataset; selected: SelectedCell; close: () => void; refresh: () => void
}) {
  const id = dataset.id
  const version = dataset.active_version.id
  const { rowId, column } = selected
  const load = useCallback((signal: AbortSignal) => getCell({ id, active_version: { id: version } }, rowId, column.id, signal),
    [id, version, rowId, column.id])
  const { data, error, loading, retry } = useResource(load, refresh)
  return <Dialog open onOpenChange={open => { if (!open) close() }} title={`Full value · ${column.name}`}
    description="Stored cell value from the active dataset version.">
    {loading && <div role="status"><LoadingState>Loading full value…</LoadingState></div>}
    {error && <div className="profile-feedback"><ErrorState>{error.message}</ErrorState>
      <Button variant="outline" onClick={retry}>Retry value</Button></div>}
    {data && <pre className="explorer-full-value" tabIndex={0}>{data.text ?? ''}</pre>}
  </Dialog>
}

export function Explorer({ dataset, refresh }: { dataset: Dataset; refresh: () => void }) {
  const [params, setParams] = useSearchParams()
  const requestedColumn = params.get('column')
  const issue = params.get('issue')
  const issueId = params.get('version') === dataset.active_version.id ? issue ?? undefined : undefined
  const [search, setSearch] = useState('')
  const [searchTerm, setSearchTerm] = useState('')
  const [pageSize, setPageSize] = useState<ViewQuery['page_size']>(25)
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState<{ id: string; direction: 'asc' | 'desc' }>()
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [draft, setDraft] = useState(defaultFilter)
  const [filter, setFilter] = useState<typeof defaultFilter>()
  const [hidden, setHidden] = useState<string[]>([])
  const [cell, setCell] = useState<SelectedCell>()
  const [collapsedColumn, setCollapsedColumn] = useState<string>()
  const searchInput = useRef<HTMLInputElement>(null)
  const filterToggle = useRef<HTMLButtonElement>(null)
  const inspectorToggle = useRef<HTMLButtonElement>(null)
  const opener = useRef<HTMLButtonElement | null>(null)
  const inspectorOpener = useRef<HTMLButtonElement | null>(null)
  const id = dataset.id
  const version = dataset.active_version.id

  useEffect(() => {
    const timer = window.setTimeout(() => setSearchTerm(search.trim()), 275)
    return () => window.clearTimeout(timer)
  }, [search])

  const schema = useRef<ExplorerColumn[]>([])
  const query = useMemo<ViewQuery>(() => ({
    page, page_size: pageSize, highlight: true, search: searchTerm, issue_id: issueId,
    columns: hidden.length ? schema.current.filter(column => !hidden.includes(column.id)).map(column => column.id) : undefined,
    sort_column: sort?.id, direction: sort?.direction,
    filter_column: filter?.column, operator: filter?.operator, value: filter && needsValue(filter.operator) ? filter.value : undefined,
  }), [page, pageSize, searchTerm, hidden, sort, filter, issueId])
  const load = useCallback((signal: AbortSignal) => getRows({ id, active_version: { id: version } }, query, signal).then(result => {
    if (!signal.aborted) schema.current = result.schema_columns
    return result
  }), [id, version, query])
  const { data, error, loading, retry } = useResource(load, refresh)
  const inspect = schema.current.some(column => column.id === requestedColumn) ? requestedColumn : null
  const inspectorVisible = !!inspect && collapsedColumn !== inspect

  useLayoutEffect(() => {
    if (data && requestedColumn && !inspect) {
      const next = new URLSearchParams(params)
      next.delete('column')
      setParams(next, { replace: true })
    }
  }, [data, requestedColumn, inspect, params, setParams])
  const availableColumns = schema.current
  const shownPage = search.trim() === searchTerm ? data : undefined
  const total = shownPage?.matching_rows ?? 0
  const maxPage = Math.max(1, Math.ceil(total / pageSize))
  const filtered = !!filter || !!searchTerm || !!issueId
  const filterColumn = availableColumns.find(column => column.id === draft.column)
  const filterKind = filterColumn?.logical_type
  const ordered = filterKind && (numeric(filterKind) || filterKind === 'date' || filterKind === 'datetime')
  const filterOptions = operations.filter(item => {
    if (item.value === 'contains') return !ordered && filterKind !== 'boolean'
    if (item.value === 'greater_than' || item.value === 'less_than') return ordered
    return true
  })
  const hint = filterKind === 'date' ? 'YYYY-MM-DD' : filterKind === 'datetime' ? 'ISO timestamp'
    : filterKind === 'boolean' ? 'true or false' : undefined

  function clearIssue() {
    setPage(1)
    setParams(current => {
      const next = new URLSearchParams(current)
      next.delete('issue')
      next.delete('version')
      return next
    })
  }

  function cycleSort(column: ExplorerColumn) {
    setPage(1)
    setSort(current => current?.id !== column.id ? { id: column.id, direction: 'asc' }
      : current.direction === 'asc' ? { id: column.id, direction: 'desc' } : undefined)
  }

  function removeFilter() {
    setFilter(undefined)
    setDraft(defaultFilter)
    setPage(1)
  }

  function clearSearch() {
    setSearch('')
    setSearchTerm('')
    setPage(1)
  }

  function closeFilters() {
    setFiltersOpen(false)
    requestAnimationFrame(() => filterToggle.current?.focus())
  }

  return <section aria-label="Dataset rows" className="explorer">
    <p className="explorer-context">{dataset.filename} · {count.format(dataset.active_version.row_count)} {dataset.active_version.row_count === 1 ? 'row' : 'rows'} · {count.format(dataset.active_version.column_count)} {dataset.active_version.column_count === 1 ? 'column' : 'columns'} · {dataset.active_version.number}</p>
    {issue && <div className="quality-issue-filter"><span>{issueId ? 'Issue-filtered view' : 'Issue belongs to a different version. Showing the full dataset.'}</span>
      <Button variant="outline" onClick={clearIssue}>Clear issue filter</Button></div>}
    <div className={`explorer-layout${inspectorVisible ? ' explorer-layout--inspection' : ''}`}>
      <div className="explorer-primary">
        <div className="explorer-toolbar">
          <Input ref={searchInput} label="Search rows" type="search" maxLength={128} value={search} placeholder="Search all columns"
            onChange={event => { setSearch(event.target.value); setPage(1) }} />
          <Button variant="outline" ref={filterToggle} aria-expanded={filtersOpen}
            aria-controls={filtersOpen ? 'explorer-filter-panel' : undefined} onClick={() => {
              setDraft(filter ?? defaultFilter)
              setFiltersOpen(open => !open)
            }}>
            <ListFilter size={16} aria-hidden="true" /> Filters {filter && <small aria-hidden="true">1</small>}
          </Button>
          <details className="explorer-columns">
            <summary>Visible columns <small>{availableColumns.length - hidden.length}/{availableColumns.length}</small></summary>
            <div className="explorer-column-options">{availableColumns.map(column => (
              <Checkbox key={column.id} label={column.name} checked={!hidden.includes(column.id)}
                disabled={availableColumns.length - hidden.length === 1 && !hidden.includes(column.id)}
                onChange={event => {
                  const checked = event.target.checked
                  setHidden(current => checked ? current.filter(value => value !== column.id) : [...current, column.id])
                }} />
            ))}</div>
          </details>
          <Select label="Rows per page" value={pageSize} onChange={event => {
            setPageSize(Number(event.target.value) as ViewQuery['page_size']); setPage(1)
          }}><option>25</option><option>50</option><option>100</option></Select>
          {inspect && !inspectorVisible && <Button variant="outline" ref={inspectorToggle}
            onClick={() => setCollapsedColumn(undefined)}>
            <PanelRightOpen size={16} aria-hidden="true" /> Show inspector
          </Button>}
        </div>
        {filtersOpen && <form id="explorer-filter-panel" aria-label="Column filters" className="explorer-filters"
          onKeyDown={event => { if (event.key === 'Escape') closeFilters() }} onSubmit={event => {
          event.preventDefault()
          if (draft.column) { setFilter(draft); setPage(1); closeFilters() }
        }}>
          <Select label="Filter column" value={draft.column} onChange={event => {
            setDraft({ ...defaultFilter, column: event.target.value })
          }}>
            <option value="">Choose a column</option>
            {availableColumns.map(column => <option key={column.id} value={column.id}>{column.name}</option>)}
          </Select>
          <Select label="Operator" value={draft.operator} disabled={!draft.column}
            onChange={event => setDraft(current => ({ ...current, operator: event.target.value as Operator }))}>
            {filterOptions.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
          </Select>
          {needsValue(draft.operator) && <Input label="Filter value" value={draft.value} maxLength={128}
            required={draft.operator === 'contains'} placeholder={hint} disabled={!draft.column}
            onChange={event => setDraft(current => ({ ...current, value: event.target.value }))} />}
          <Button type="submit" variant="outline" disabled={!draft.column}>Apply filter</Button>
          <Button variant="quiet" onClick={closeFilters}>Cancel filter edit</Button>
        </form>}
        {(filter || search) && <ul className="explorer-chips" aria-label="Active filters">
          {filter && <li><button type="button" className="explorer-chip" aria-label="Remove column filter" onClick={() => {
            removeFilter()
            requestAnimationFrame(() => filterToggle.current?.focus())
          }}>
            <span>{availableColumns.find(column => column.id === filter.column)?.name} · {operations.find(item => item.value === filter.operator)?.label}
              {needsValue(filter.operator) ? ` “${filter.value}”` : ''}</span>
            <X size={14} aria-hidden="true" />
          </button></li>}
          {search && <li><button type="button" className="explorer-chip" aria-label="Clear search" onClick={() => { clearSearch(); searchInput.current?.focus() }}>
            <span>Search · {search}</span><X size={14} aria-hidden="true" />
          </button></li>}
          <li><Button variant="quiet" className="explorer-clear" onClick={() => {
            removeFilter()
            clearSearch()
            requestAnimationFrame(() => filterToggle.current?.focus())
          }}>Clear filters</Button></li>
        </ul>}
        {error && search.trim() === searchTerm && <div className="profile-feedback"><ErrorState>{error.message}</ErrorState>
          <Button variant="outline" onClick={retry}>Retry rows</Button></div>}
        {shownPage && shownPage.rows.length === 0 && <p className="explorer-empty">
          {total ? 'This page has no rows. Choose a previous page.' : filtered ? 'No rows match this view.' : 'No rows in this version.'}
        </p>}
        {shownPage && shownPage.rows.length > 0 && <Table caption="Dataset table" scrollClassName="explorer-scroll explorer-table-region"
          className="explorer-table">
          <thead><tr><th scope="col" className="explorer-number" title="Position in the current view, not a stored row ID">Position</th>
            {shownPage.columns.map(column => (
              <th key={column.id} scope="col" aria-sort={sort?.id === column.id
                ? sort.direction === 'asc' ? 'ascending' : 'descending' : undefined}>
                <button className="explorer-sort" onClick={() => cycleSort(column)} aria-label={`Sort by ${column.name}`}>
                  <span>{column.name}</span>
                  {sort?.id === column.id
                    ? sort.direction === 'asc' ? <ArrowUp size={14} aria-hidden="true" /> : <ArrowDown size={14} aria-hidden="true" />
                    : <ArrowDownUp size={12} className="sort-available" aria-hidden="true" />}
                </button>
                <button className="explorer-inspect" onClick={event => {
                  inspectorOpener.current = event.currentTarget
                  setCollapsedColumn(undefined)
                  setParams(current => {
                    const next = new URLSearchParams(current)
                    next.set('column', column.id)
                    return next
                  })
                }} aria-label={`Inspect ${column.name}`}>{column.logical_type}{column.type_evidence?.role === 'identifier' && ' (ID)'} · Inspect</button>
              </th>
            ))}
          </tr></thead>
          <tbody>{shownPage.rows.map((row, offset) => <tr key={row.id}>
            <th scope="row" className="explorer-number">{count.format((shownPage.page - 1) * shownPage.page_size + offset + 1)}</th>
            {row.cells.map((value, index) => <td key={shownPage.columns[index].id}
              className={value.kind === 'integer' || value.kind === 'decimal'
                || (value.kind === 'text' && numeric(shownPage.columns[index].logical_type)) ? 'explorer-number' : undefined}>
              {row.flags?.[shownPage.columns[index].id]?.map(flag => <small className="cell-flag" key={flag}>{flag}</small>)}
              {value.truncated ? <button className="profile-link" aria-label={`View full ${shownPage.columns[index].name} value, row ${(shownPage.page - 1) * shownPage.page_size + offset + 1}`}
                onClick={event => { opener.current = event.currentTarget; setCell({ rowId: row.id, column: shownPage.columns[index] }) }}>
                <ValueLabel value={value} />
              </button> : <ValueLabel value={value} />}
            </td>)}
          </tr>)}</tbody>
        </Table>}
        <footer className="explorer-footer">
          <div className="explorer-result-summary">
            <div className="explorer-results" role="status">
              {search.trim() !== searchTerm ? <LoadingState>Searching rows…</LoadingState>
                : loading ? <LoadingState>Loading dataset rows…</LoadingState>
                  : shownPage ? <span>{filtered ? `${count.format(total)} matching rows of ${count.format(shownPage.total_rows)}`
                    : `${count.format(total)} rows`}</span> : null}
            </div>
            <p className="explorer-position-note">Positions follow the current view.</p>
          </div>
          {shownPage && (!!total || page > 1) && <nav className="explorer-pages" aria-label="Dataset pagination">
            <Button variant="outline" aria-label="Previous page" title="Previous page" disabled={page <= 1}
              onClick={() => setPage(current => Math.max(1, Math.min(current - 1, maxPage)))}>
              <ChevronLeft size={16} aria-hidden="true" />
            </Button>
            <span>Page {count.format(page)} of {count.format(maxPage)}</span>
            <Button variant="outline" aria-label="Next page" title="Next page" disabled={page >= maxPage}
              onClick={() => setPage(current => current + 1)}>
              <ChevronRight size={16} aria-hidden="true" />
            </Button>
          </nav>}
        </footer>
      </div>
      {inspect && inspectorVisible && <Inspector dataset={dataset} columnId={inspect} refresh={refresh} collapse={() => {
        setCollapsedColumn(inspect)
        requestAnimationFrame(() => inspectorToggle.current?.focus())
      }} close={() => {
        setParams(current => {
          const next = new URLSearchParams(current)
          next.delete('column')
          return next
        })
        requestAnimationFrame(() => inspectorOpener.current?.focus())
      }} />}
    </div>
    {cell && <FullCell dataset={dataset} selected={cell} refresh={refresh} close={() => {
      setCell(undefined)
      requestAnimationFrame(() => opener.current?.focus())
    }} />}
  </section>
}
