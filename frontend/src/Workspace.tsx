import {
  GitCompare, ClipboardCheck, Database, ArrowDownToLine, ArrowLeft, ChartNoAxesCombined, Columns3, History, LayoutDashboard, LogOut,
  ListOrdered, PanelLeftClose, PanelLeftOpen, ShieldCheck, SlidersHorizontal, Sparkles,
} from 'lucide-react'
import { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { Link, NavLink, Outlet, useOutletContext } from 'react-router-dom'
import { hostedLimits, exportReminder } from './HostedNotice'
import { SqlWorkspace } from './SqlWorkspace'
import { DatasetManager } from './DatasetManager'
import { Header } from './Header'
import { Pipelines } from './Pipelines'
import { ExportWorkspace } from './ExportWorkspace'
import { HistoryNavigation } from './HistoryNavigation'
import { HistoryWorkspace } from './HistoryWorkspace'
import { Transform } from './Transform'
import type { MutationGate } from './Transform'
import { currentDataset, endWorkspace } from './api/imports'
import type { Dataset, WorkspaceSession } from './api/imports'
import { Explorer } from './exploration/Explorer'
import { Overview } from './exploration/Overview'
import { Quality } from './Quality'
import { Button, Dialog, Tooltip } from './ui/controls'
import { EmptyState, ErrorState, LoadingState, PageHeading } from './ui/presentation'

const AssessmentWorkspace = lazy(() => import('./assessments/Workspace'))
const AnalyticsWorkspace = lazy(() => import('./analytics/AnalyticsWorkspace'))

export const workspacePages = [
  { slug: 'overview', name: 'Overview', Icon: LayoutDashboard, style: 'editorial',
    description: 'Dataset dimensions, column types and quality findings will appear here after import.' },
  { slug: 'data-explorer', name: 'Data Explorer', Icon: Columns3, style: 'hybrid',
    description: 'Browse rows and inspect columns once a dataset is available.' },
  { slug: 'data-quality', name: 'Data Quality', Icon: ShieldCheck, style: 'hybrid',
    description: 'Quality checks and their evidence will appear here after a dataset is profiled.' },
  { slug: 'clean', name: 'Clean', Icon: Sparkles, style: 'hybrid',
    description: 'Review data quality issues and preview cleaning operations once a dataset is available.' },
  { slug: 'transform', name: 'Transform', Icon: SlidersHorizontal, style: 'hybrid',
    description: 'Configure and preview changes to rows and columns once a dataset is available.' },
  { slug: 'pipelines', name: 'Pipelines', Icon: ListOrdered, style: 'hybrid',
    description: 'Import a dataset to build or restore a workflow.' },
  { slug: 'analytics', name: 'Analytics', Icon: ChartNoAxesCombined, style: 'precision',
    description: 'Statistics and charts will appear here once a dataset is available.' },
  { slug: 'ml-readiness', name: 'ML Readiness', Icon: ClipboardCheck, style: 'precision',
    description: 'Import data to review your target and features.' },
  { slug: 'comparison', name: 'Dataset Comparison', Icon: GitCompare, style: 'precision',
    description: 'Import two datasets to compare their versions.' },
  { slug: 'sql', name: 'SQL', Icon: Database, style: 'precision',
    description: 'Import a dataset to run local SQL queries.' },
  { slug: 'history', name: 'History', Icon: History, style: 'hybrid',
    description: 'Dataset versions and applied operations will appear here once a dataset is available.' },
  { slug: 'export', name: 'Export', Icon: ArrowDownToLine, style: 'precision',
    description: 'Export options will appear here once a dataset version is available.' },
] as const

type DatasetState =
  | { loading: true }
  | ({ loading: false; failed?: false } & WorkspaceSession)
  | { loading: false; failed: true; dataset: null }

function useWorkspaceSession() {
  const [state, setState] = useState<DatasetState>({ loading: true })
  const pending = useRef<AbortController | null>(null)
  const ending = useRef(false)

  const refresh = useCallback(() => {
    if (ending.current || pending.current) return
    const request = new AbortController()
    pending.current = request
    void currentDataset(request.signal).then(
      result => { if (!request.signal.aborted) setState({ loading: false, ...result }) },
      () => { if (!request.signal.aborted) setState({ loading: false, dataset: null, failed: true }) },
    ).finally(() => { if (pending.current === request) pending.current = null })
  }, [])

  useEffect(() => {
    refresh()
    const timer = hostedLimits() ? undefined : window.setInterval(refresh, 30_000)
    window.addEventListener('focus', refresh)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
      pending.current?.abort()
      pending.current = null
    }
  }, [refresh])

  async function terminate() {
    ending.current = true
    pending.current?.abort()
    pending.current = null
    try {
      await endWorkspace()
      setState({ loading: false, status: 'none', dataset: null, session: null })
    } finally {
      ending.current = false
    }
  }

  const adoptVersion = useCallback((dataset: Dataset, base: string) => {
    if (ending.current) return
    pending.current?.abort()
    pending.current = null
    setState(previous => !previous.loading && !previous.failed && previous.dataset?.id === dataset.id
      && previous.dataset.active_version.id === base
      && (dataset.history_revision === undefined || previous.dataset.history_revision === dataset.history_revision - 1)
      ? { ...previous, dataset: { ...dataset, display_name: previous.dataset.display_name } } : previous)
  }, [])

  function reloadCatalog() {
    pending.current?.abort()
    pending.current = null
    setState({ loading: true })
    refresh()
  }
  return { state, refresh, reloadCatalog, terminate, adoptVersion }
}

function EndWorkspace({ onEnd }: { onEnd: () => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function terminate() {
    setPending(true)
    setError('')
    try {
      await onEnd()
      setOpen(false)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not end the workspace. Try again.')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="workspace-session-action">
      <Dialog open={open} onOpenChange={next => {
        if (!pending) { setOpen(next); setError('') }
      }} title="End workspace?" description="Ending this workspace removes its temporarily stored datasets, versions, and pending previews."
        trigger={<Button variant="outline" aria-label="End workspace" title="End workspace"><LogOut className="workspace-end-icon" size={16} aria-hidden="true" /><span className="workspace-end-label">End workspace</span></Button>}>
        <div className="workspace-end-actions">
          {error && <ErrorState>{error}</ErrorState>}
          {pending && <div role="status"><LoadingState>Ending workspace…</LoadingState></div>}
          <Button variant="outline" disabled={pending} onClick={() => setOpen(false)}>Keep workspace</Button>
          <Button disabled={pending} onClick={() => { void terminate() }}>End workspace and delete data</Button>
        </div>
      </Dialog>
    </div>
  )
}

const narrowViewport = '(max-width: 640px)'

function subscribeToViewport(onChange: () => void) {
  const query = window.matchMedia?.(narrowViewport)
  query?.addEventListener('change', onChange)
  return () => query?.removeEventListener('change', onChange)
}

const isNarrowViewport = () => window.matchMedia?.(narrowViewport).matches ?? false

export function Workspace() {
  const { state: datasetState, refresh, reloadCatalog, terminate, adoptVersion } = useWorkspaceSession()
  const main = useRef<HTMLElement>(null)
  const mutating = useRef(false)
  const [mutationBusy, setMutationBusy] = useState(false)
  const beginMutation = useCallback(() => {
    if (mutating.current) return undefined
    mutating.current = true
    setMutationBusy(true)
    return () => { mutating.current = false; setMutationBusy(false) }
  }, [])
  const gate = { busy: mutationBusy, begin: beginMutation }
  const dataset = datasetState.loading ? null : datasetState.dataset
  const hasSession = !datasetState.loading && !datasetState.failed && datasetState.status === 'active'
  const narrow = useSyncExternalStore(subscribeToViewport, isNarrowViewport)
  const [desktopCollapsed, setDesktopCollapsed] = useState(false)
  const [mobileCollapsed, setMobileCollapsed] = useState(true)
  const collapsed = narrow ? mobileCollapsed : desktopCollapsed
  const setCollapsed = narrow ? setMobileCollapsed : setDesktopCollapsed
  const ToggleIcon = collapsed ? PanelLeftOpen : PanelLeftClose
  const toggleLabel = collapsed ? 'Expand sidebar' : 'Collapse sidebar'

  return (
    <div className="workspace" data-collapsed={collapsed}>
      <Header>
        <div className="dataset-context">
          {dataset ? <DatasetManager key={dataset.active_version.id} dataset={dataset} gate={gate} reload={reloadCatalog} /> : <span>Dataset</span>}
          <strong title={dataset?.display_name ?? dataset?.filename}>{dataset?.display_name ?? dataset?.filename ?? (datasetState.loading ? 'Loading dataset…' : datasetState.failed ? 'Unavailable' : 'No dataset loaded')}</strong>
        </div>
        <div className="workspace-actions" role="group" aria-label="Dataset actions">
          <HistoryNavigation dataset={dataset} gate={gate} refresh={refresh} onCommit={adoptVersion} />
          {dataset ? <Link className="button button--outline" to="/workspace/export"><ArrowDownToLine size={16} aria-hidden="true" />Export</Link>
            : <Button variant="outline" disabled><ArrowDownToLine size={16} aria-hidden="true" />Export</Button>}
        </div>
      </Header>
      <div className="workspace-body">
        <aside className="sidebar">
          <div className="sidebar-top">
            <span className="eyebrow sidebar-label">Workspace</span>
            <Tooltip label={toggleLabel}>
              <Button variant="quiet" aria-label={toggleLabel} aria-expanded={!collapsed} aria-controls="workspace-nav"
                onClick={() => setCollapsed(previous => !previous)}>
                <ToggleIcon size={18} aria-hidden="true" />
              </Button>
            </Tooltip>
          </div>
          <nav id="workspace-nav" aria-label="Workspace navigation">
            {workspacePages.filter(page => page.slug !== 'sql' || !hostedLimits()).map(({ slug, name, Icon }) => (
              <Tooltip key={slug} label={name}>
                <NavLink to={`/workspace/${slug}`} aria-label={name}
                  data-section-start={['clean', 'analytics', 'history'].includes(slug) || undefined}
                  onClick={() => { if (narrow) setMobileCollapsed(true) }}>
                  <Icon size={17} aria-hidden="true" /><span className="sidebar-label">{name}</span>
                </NavLink>
              </Tooltip>
            ))}
          </nav>
          <dl className="sidebar-status">
            <div><dt>Active version</dt><dd>{dataset?.active_version?.number ?? 'None'}</dd></div>
            <div><dt>Original dataset</dt><dd>{dataset?.original_version ? 'Preserved' : 'None imported'}</dd></div>
          </dl>
          {hasSession && <EndWorkspace onEnd={async () => {
            const release = beginMutation()
            if (!release) throw new Error('Wait for the current operation to finish.')
            try {
              await terminate()
              requestAnimationFrame(() => main.current?.focus())
            } finally { release() }
          }} />}
        </aside>
        <main className="workspace-main" id="main-content" tabIndex={-1} ref={main}>
          <Outlet key={dataset?.id} context={{ state: datasetState, refresh, adoptVersion, gate }} />
        </main>
      </div>
    </div>
  )
}

export function WorkspacePage({ page }: { page: typeof workspacePages[number] }) {
  const hosted = Boolean(hostedLimits())
  const { Icon, description, name, style } = page
  const { state, refresh, adoptVersion, gate } = useOutletContext<{
    state: DatasetState; refresh: () => void; adoptVersion: (dataset: Dataset, base: string) => void; gate: MutationGate
  }>()
  const focusTarget = useRef<HTMLDivElement>(null)

  useEffect(() => {
    focusTarget.current?.focus()
  }, [name])

  return (
    <div className={`workspace-page workspace-page--${style}${page.slug === 'data-explorer' && !state.loading && state.dataset ? ' workspace-page--explorer' : ''}`} ref={focusTarget} tabIndex={-1}
      aria-label={name} role="region">
      <PageHeading>{name}</PageHeading>
      {hosted && !state.loading && state.dataset && <p className="hosted-notice">Temporary workspace. {exportReminder}</p>}
      {state.loading ? <div role="status"><LoadingState>Loading dataset…</LoadingState></div>
        : state.failed ? (
          <EmptyState title="Workspace unavailable" action={<Button onClick={refresh}>Retry workspace</Button>}>
            <ErrorState>{hosted
              ? 'Could not reach Refyn. The hosted demo may be waking up. Wait briefly, then retry.'
              : 'Could not load the active workspace. Check the connection and try again.'}</ErrorState>
          </EmptyState>
        ) : state.status === 'expired' ? (
          <EmptyState title="Workspace expired" action={<Link className="button button--primary" to="/">Start a new import</Link>}>
            Temporary data is cleared when a workspace expires or the service restarts. Import your original file or a previous export to continue.
          </EmptyState>
        )
          : state.dataset && (page.slug === 'ml-readiness' || page.slug === 'comparison') ? (
            <Suspense fallback={<p role="status">Reading datasets...</p>}>
              <AssessmentWorkspace key={page.slug + state.dataset.active_version.id} ml={page.slug === 'ml-readiness'} dataset={state.dataset} refresh={refresh} />
            </Suspense>
          ) : page.slug === 'sql' && hosted ? <p>SQL is available in local installations only.</p>
          : state.dataset && page.slug === 'sql' ? (
            <SqlWorkspace key={state.dataset.active_version.id} dataset={state.dataset} refresh={refresh} />
          ) : state.dataset && page.slug === 'clean' ? (
            <Transform clean key={`clean/${state.dataset.id}`} dataset={state.dataset} refresh={refresh} onCommit={adoptVersion} gate={gate} />
          ) : state.dataset && page.slug === 'transform' ? (
            <Transform key={state.dataset.id} dataset={state.dataset} refresh={refresh} onCommit={adoptVersion} gate={gate} />
          ) : state.dataset && page.slug === 'pipelines' ? (
            <Pipelines key={state.dataset.active_version.id} dataset={state.dataset} refresh={refresh} onCommit={adoptVersion} gate={gate} />
          ) : state.dataset && page.slug === 'export' ? (
            <ExportWorkspace key={state.dataset.id} dataset={state.dataset} refresh={refresh} />
          ) : state.dataset && page.slug === 'analytics' ? (
            <Suspense fallback={<div role="status"><LoadingState>Loading analytics workspace…</LoadingState></div>}>
              <AnalyticsWorkspace key={state.dataset.id} dataset={state.dataset} refresh={refresh} />
            </Suspense>
          ) : state.dataset && page.slug === 'history' ? (
            <HistoryWorkspace key={state.dataset.id} dataset={state.dataset} refresh={refresh} onCommit={adoptVersion} gate={gate} />
          ) : state.dataset && page.slug === 'data-quality' ? (
            <Quality dataset={state.dataset} refresh={refresh} />
          ) : state.dataset && page.slug === 'overview' ? (
            <Overview dataset={state.dataset} refresh={refresh} />
          ) : state.dataset && page.slug === 'data-explorer' ? (
            <Explorer key={state.dataset.active_version.id} dataset={state.dataset} refresh={refresh} />
          ) : (
            <EmptyState title={state.dataset ? 'Feature unavailable' : 'No dataset loaded'} icon={<Icon size={20} />}
              action={<Link className="button button--primary" to={state.dataset ? '/workspace/overview' : '/'}>
                <ArrowLeft size={16} aria-hidden="true" /> {state.dataset ? 'Back to Overview' : 'Back to Home'}
              </Link>}>
              {state.dataset ? 'This workspace feature is not available in the current release.' : description}
            </EmptyState>
          )}
    </div>
  )
}
