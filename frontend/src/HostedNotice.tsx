import { formatFileSize } from './ImportWorkflow'

type HostedLimits = { upload: number; rows: number; columns: number; cells: number }

export function hostedLimits(): HostedLimits | undefined {
  const config = document.querySelector<HTMLMetaElement>('meta[name="refyn-hosted"]')
  return config ? JSON.parse(config.content) as HostedLimits : undefined
}

export function HostedNotice({ limits }: { limits: HostedLimits }) {
  const number = new Intl.NumberFormat()
  return (
    <p className="hosted-notice">
      Hosted demo. Upload up to {formatFileSize(limits.upload)}, {number.format(limits.rows)} rows,
      {' '}{number.format(limits.columns)} columns and {number.format(limits.cells)} cells per dataset.
      Workspace storage is temporary and may be lost after inactivity or a service restart.
      Export your results before leaving.
    </p>
  )
}
