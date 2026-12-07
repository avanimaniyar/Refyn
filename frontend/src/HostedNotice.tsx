type HostedLimits = { upload: number; rows: number; columns: number; cells: number }

export function hostedLimits(): HostedLimits | undefined {
  const config = document.querySelector<HTMLMetaElement>('meta[name="refyn-hosted"]')
  return config ? JSON.parse(config.content) as HostedLimits : undefined
}

export const exportReminder = 'Export your results before leaving.'
