import { Link, Navigate, Route, Routes } from 'react-router-dom'
import { Header } from './Header'
import { Home } from './Home'
import { Workspace, WorkspacePage, workspacePages } from './Workspace'
import { TooltipProvider } from './ui/controls'
import { PageHeading } from './ui/presentation'

export function App() {
  return (
    <TooltipProvider delayDuration={300}>
      <a className="skip-link" href="#main-content">Skip to content</a>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/workspace" element={<Workspace />}>
          <Route index element={<Navigate to="overview" replace />} />
          {workspacePages.map(page => (
            <Route key={page.slug} path={page.slug} element={<WorkspacePage page={page} />} />
          ))}
        </Route>
        <Route path="*" element={
          <>
            <Header />
            <main id="main-content" className="home" tabIndex={-1}>
              <PageHeading description="Check the address or return to the Home page.">Page not found</PageHeading>
              <Link className="button button--outline" to="/">Back to Home</Link>
            </main>
          </>
        } />
      </Routes>
    </TooltipProvider>
  )
}
