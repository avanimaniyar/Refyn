import { CircleAlert, LoaderCircle } from 'lucide-react'
import type { ComponentProps, ReactNode } from 'react'

export function StatusIndicator({ children, tone = 'neutral' }: {
  children: ReactNode
  tone?: 'neutral' | 'success' | 'warning' | 'error' | 'info'
}) {
  return <span className={`status status--${tone}`}><span aria-hidden="true" />{children}</span>
}

export function LoadingState({ children }: { children: ReactNode }) {
  return <span className="state-inline"><LoaderCircle aria-hidden="true" size={15} />{children}</span>
}

export function ErrorState({ children, announce = true }: { children: ReactNode; announce?: boolean }) {
  return <span className="state-inline state-error" role={announce ? 'alert' : undefined}>
    <CircleAlert aria-hidden="true" size={15} />{children}
  </span>
}

export function EmptyState({ icon, title, children, action }: {
  icon?: ReactNode
  title: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <section className="empty-state">
      {icon && <span className="empty-icon" aria-hidden="true">{icon}</span>}
      <h2>{title}</h2>
      <p>{children}</p>
      {action}
    </section>
  )
}

export function PageHeading({ children, eyebrow, description }: {
  children: ReactNode
  eyebrow?: string
  description?: string
}) {
  return (
    <header className="page-heading">
      {eyebrow && <p className="eyebrow">{eyebrow}</p>}
      <h1>{children}</h1>
      {description && <p className="page-description">{description}</p>}
    </header>
  )
}

export function Table({ caption, className = '', scrollClassName = '', ...props }: Omit<ComponentProps<'table'>, 'caption'> & {
  caption: string
  scrollClassName?: string
}) {
  return (
    <div className={`table-scroll ${scrollClassName}`} role="region" aria-label={caption} tabIndex={0}>
      <table className={`data-table ${className}`} {...props}>
        <caption>{caption}</caption>
        {props.children}
      </table>
    </div>
  )
}
