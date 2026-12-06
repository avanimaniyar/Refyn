const standard = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 })
const scientific = new Intl.NumberFormat(undefined, { notation: 'scientific', maximumSignificantDigits: 4 })

export function formatMagnitude(value: number | null) {
  if (value === null) return 'Unavailable'
  const magnitude = Math.abs(value)
  return (magnitude >= 1e7 || (magnitude > 0 && magnitude < 0.01) ? scientific : standard).format(value)
}
