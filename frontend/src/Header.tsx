import { ArrowUpRight } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, NavLink } from 'react-router-dom'

export function Header({ children }: { children?: ReactNode }) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link to="/" className="brand" aria-label="Refyn home">
          <span className="wordmark">refyn</span>
          <span className="brand-subtitle">DATA PREPARATION &amp; ANALYTICS STUDIO</span>
        </Link>
        {children ?? (
          <nav aria-label="Main navigation" className="topbar-nav">
            <NavLink to="/" end>Home</NavLink>
            <NavLink to="/workspace/overview">Workspace <ArrowUpRight size={15} aria-hidden="true" /></NavLink>
          </nav>
        )}
      </div>
    </header>
  )
}
