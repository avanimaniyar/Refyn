import * as DialogPrimitive from '@radix-ui/react-dialog'
import * as TabsPrimitive from '@radix-ui/react-tabs'
import * as TooltipPrimitive from '@radix-ui/react-tooltip'
import { X } from 'lucide-react'
import { useId } from 'react'
import type { ComponentProps, ReactElement, ReactNode } from 'react'

export function Button({ className = '', variant = 'primary', type = 'button', ...props }: ComponentProps<'button'> & {
  variant?: 'primary' | 'outline' | 'quiet'
}) {
  return <button type={type} className={`button button--${variant} ${className}`} {...props} />
}

export function Input({ label, id, className = '', ...props }: ComponentProps<'input'> & { label: string }) {
  const generatedId = useId()
  return (
    <label className="field" htmlFor={id ?? generatedId}>
      {label}
      <input id={id ?? generatedId} className={`field-control ${className}`} {...props} />
    </label>
  )
}

export function Select({ label, id, className = '', ...props }: ComponentProps<'select'> & { label: string }) {
  const generatedId = useId()
  return (
    <label className="field" htmlFor={id ?? generatedId}>
      {label}
      <select id={id ?? generatedId} className={`field-control ${className}`} {...props} />
    </label>
  )
}

type ChoiceProps = Omit<ComponentProps<'input'>, 'type'> & { label: string }

function Choice({ label, type, ...props }: ChoiceProps & { type: 'checkbox' | 'radio' }) {
  return <label className="choice"><input type={type} {...props} />{label}</label>
}

export function Checkbox(props: ChoiceProps) {
  return <Choice type="checkbox" {...props} />
}

export function Radio(props: ChoiceProps) {
  return <Choice type="radio" {...props} />
}

export const Tabs = TabsPrimitive.Root

export function TabList({ className = '', ...props }: ComponentProps<typeof TabsPrimitive.List>) {
  return <TabsPrimitive.List className={`tab-list ${className}`} {...props} />
}

export function Tab({ className = '', ...props }: ComponentProps<typeof TabsPrimitive.Trigger>) {
  return <TabsPrimitive.Trigger className={`tab ${className}`} {...props} />
}

export const TabPanel = TabsPrimitive.Content

export function Dialog({ trigger, title, description, children, open, onOpenChange, wide = false }: {
  wide?: boolean
  trigger?: ReactElement
  title: string
  description: string
  children?: ReactNode
  open?: boolean
  onOpenChange?: (open: boolean) => void
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      {trigger && <DialogPrimitive.Trigger asChild>{trigger}</DialogPrimitive.Trigger>}
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="dialog-overlay" />
        <DialogPrimitive.Content className={wide ? 'dialog dialog--wide' : 'dialog'}>
          <DialogPrimitive.Title>{title}</DialogPrimitive.Title>
          <DialogPrimitive.Description>{description}</DialogPrimitive.Description>
          {children}
          <DialogPrimitive.Close asChild>
            <Button variant="quiet" className="dialog-close" aria-label="Close"><X size={18} /></Button>
          </DialogPrimitive.Close>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

export const TooltipProvider = TooltipPrimitive.Provider

export function Tooltip({ children, label }: { children: ReactElement; label: string }) {
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content className="tooltip" sideOffset={6}>{label}</TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  )
}
