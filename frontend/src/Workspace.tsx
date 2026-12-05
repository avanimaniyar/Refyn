import {
  ArrowDownToLine, ArrowLeft, ChartNoAxesCombined, Columns3, History, LayoutDashboard,
  PanelLeftClose, PanelLeftOpen, Redo2, ShieldCheck, SlidersHorizontal, Sparkles, Undo2,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useOutletContext } from 'react-router-dom'
import { Header } from './Header'
import { currentDataset } from './api/imports'
import type { Dataset } from './api/imports'
import { DatasetDetails } from './ImportWorkflow'
import { Button, Tooltip } from './ui/controls'
import { EmptyState, ErrorState, LoadingState, PageHeading } from './ui/presentation'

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
  { slug: 'analytics', name: 'Analytics', Icon: ChartNoAxesCombined, style: 'precision',
    description: 'Statistics and charts will appear here once a dataset is available.' },
  { slug: 'history', name: 'History', Icon: History, style: 'hybrid',
    description: 'Dataset versions and applied operations will appear here once a dataset is available.' },
  { slug: 'export', name: 'Export', Icon: ArrowDownToLine, style: 'precision',
    description: 'Export options will appear here once a dataset version is available.' },
] as const

type DatasetState = { loading: true } | { loading: false; dataset: Dataset | null; failed?: boolean }

export function Workspace() {
  const [datasetState, setDatasetState] = useState<DatasetState>({ loading: true })

  useEffect(() => {
    const controller = new AbortController()
    void currentDataset(controller.signal).then(
      ({ dataset }) => {
        if (!controller.signal.aborted) setDatasetState({ loading: false, dataset })
      },
      () => {
        if (!controller.signal.aborted) setDatasetState({ loading: false, dataset: null, failed: true })
      },
    )
    return () => controller.abort()
  }, [])

  const dataset = datasetState.loading ? null : datasetState.dataset
  const [collapsed, setCollapsed] = useState(false)
  const ToggleIcon = collapsed ? PanelLeftOpen : PanelLeftClose
  const toggleLabel = collapsed ? 'Expand sidebar' : 'Collapse sidebar'

  return (
    <div className="workspace" data-collapsed={collapsed}>
      <Header>
        <div className="dataset-context">
          <span>Dataset</span>
          <strong>{dataset?.filename ?? (datasetState.loading ? 'Loading dataset…' : datasetState.failed ? 'Unavailable' : 'No dataset loaded')}</strong>
        </div>
        <div className="workspace-actions" role="group" aria-label="Dataset actions">
          <Button variant="quiet" disabled aria-label="Undo"><Undo2 size={17} aria-hidden="true" /></Button>
          <Button variant="quiet" disabled aria-label="Redo"><Redo2 size={17} aria-hidden="true" /></Button>
          <Button variant="outline" disabled><ArrowDownToLine size={16} aria-hidden="true" />Export</Button>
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
            {workspacePages.map(({ slug, name, Icon }) => (
              <Tooltip key={slug} label={name}>
                <NavLink to={`/workspace/${slug}`} aria-label={name}>
                  <Icon size={17} aria-hidden="true" /><span className="sidebar-label">{name}</span>
                </NavLink>
              </Tooltip>
            ))}
          </nav>
          <dl className="sidebar-status">
            <div><dt>Active version</dt><dd>{dataset ? 'V01' : 'None'}</dd></div>
            <div><dt>Original dataset</dt><dd>{dataset ? 'Preserved' : 'None imported'}</dd></div>
          </dl>
        </aside>
        <main className="workspace-main" id="main-content" tabIndex={-1}>
          <Outlet context={datasetState} />
        </main>
      </div>
    </div>
  )
}

export function WorkspacePage({ page }: { page: typeof workspacePages[number] }) {
  const { Icon, description, name, style } = page
  const state = useOutletContext<DatasetState>()
  const focusTarget = useRef<HTMLDivElement>(null)

  useEffect(() => {
    focusTarget.current?.focus()
  }, [name])

  return (
    <div className={`workspace-page workspace-page--${style}`} ref={focusTarget} tabIndex={-1}
      aria-label={name} role="region">
      <PageHeading>{name}</PageHeading>
      {state.loading ? <div role="status"><LoadingState>Loading dataset…</LoadingState></div>
        : state.failed ? <ErrorState>Could not load the active dataset. Reload the page to try again.</ErrorState>
          : state.dataset && page.slug === 'overview' ? (
            <section className="dataset-overview" aria-label="Imported dataset">
              <h2>{state.dataset.filename}</h2>
              <DatasetDetails dataset={state.dataset} />
              <p>Original source and initial version preserved in this temporary workspace.</p>
              <Link className="button button--outline" to="/">Import another dataset</Link>
            </section>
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
