import { useEffect, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import { ErrorState, LoadingState } from '../ui/presentation'

type ChartOptions = Record<string, unknown>
type ChartNode = HTMLDivElement & { _fullLayout?: { xaxis: { p2c: (pixel: number) => number }; yaxis: { p2c: (pixel: number) => number } } }
export type CellHover = { variables: string; coefficient: string; pairs: string; reason?: string }
const grid = { gridcolor: '#eae5e8', zerolinecolor: '#d9d3d6', automargin: true }
export const palette = ['#583746', '#376465', '#71613b', '#5a5288', '#a05a42', '#3e617e', '#637640', '#923e65', '#63595d', '#555555']
export const chartText = (text: string) => text.replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[char] ?? char)

export const compactLabel = (text: string, max = 22) => {
  const characters = Array.from(text)
  return chartText(characters.length > max ? characters.slice(0, max - 1).join('') + '…' : text)
}

export function Plot({ label, traces, xAxis, yAxis, height = 252, legend = false, annotations, minWidth, plotBackground = '#fff', cellHover }: {
  label: string; traces: ChartOptions[]; xAxis?: ChartOptions; yAxis?: ChartOptions; height?: number; legend?: boolean
  annotations?: ChartOptions[]; minWidth?: number; plotBackground?: string; cellHover?: CellHover[][]
}) {
  const node = useRef<ChartNode>(null)
  const [hover, setHover] = useState<{ cell: CellHover; x: number; y: number }>()
  function hoverCell(event: PointerEvent) {
    const graph = node.current
    const surface = graph?.querySelector('.nsewdrag')?.getBoundingClientRect()
    const axes = graph?._fullLayout
    if (!surface || !axes || event.buttons || event.clientX < surface.left || event.clientX > surface.right
      || event.clientY < surface.top || event.clientY > surface.bottom) {
      setHover(undefined)
      return
    }
    // Use Plotly's live pixel-to-data mapping so zoom and pan keep the hover aligned with the cell.
    const column = Math.round(axes.xaxis.p2c(event.clientX - surface.left))
    const row = Math.round(axes.yaxis.p2c(event.clientY - surface.top))
    const cell = cellHover?.[row]?.[column]
    setHover(cell ? { cell, x: Math.max(8, Math.min(event.clientX + 12, window.innerWidth - 258)),
      y: Math.max(8, Math.min(event.clientY + 12, window.innerHeight - 122)) } : undefined)
  }
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  useEffect(() => {
    const element = node.current
    if (!element) return
    let alive = true
    let cleanup: (() => void) | undefined
    void import('plotly.js-cartesian-dist-min').then(async ({ default: plotly }) => {
      if (!alive) return
      let observer: ResizeObserver | undefined
      cleanup = () => { observer?.disconnect(); plotly.purge(element) }
      await plotly.newPlot(element, traces, {
        height, autosize: true, paper_bgcolor: '#fff', plot_bgcolor: plotBackground,
        font: { family: 'Switzer, sans-serif', size: 12, color: '#30262b' },
        margin: { l: 38, r: 14, t: 30, b: 35 }, annotations,
        xaxis: { ...grid, ...xAxis }, yaxis: { ...grid, ...yAxis },
        showlegend: legend, legend: { orientation: 'h', y: -0.24, entrywidthmode: 'fraction', entrywidth: 0.5 },
        hoverlabel: { bgcolor: '#fff', font: { size: 13 } }, hovermode: 'closest', dragmode: 'zoom',
      }, {
        responsive: true, displaylogo: false, displayModeBar: true, scrollZoom: false,
        showLink: false, showSendToCloud: false, showEditInChartStudio: false,
        modeBarButtons: [['zoom2d', 'pan2d', 'resetScale2d']],
      })
      if (!alive) return
      setStatus('ready')
      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(() => {
          if (element.clientWidth && alive) void plotly.Plots.resize(element).catch(() => undefined)
        })
        observer.observe(element)
      }
    }).catch(() => { if (alive) setStatus('failed') })
    return () => { alive = false; cleanup?.() }
  }, [traces, xAxis, yAxis, height, legend, annotations, plotBackground])
  return <figure className="analytics-plot" aria-label={label}
    onPointerMove={cellHover ? hoverCell : undefined} onPointerLeave={cellHover ? () => setHover(undefined) : undefined}
    onPointerDown={cellHover ? () => setHover(undefined) : undefined}>
    {status === 'loading' && <div role="status"><LoadingState>Loading chart…</LoadingState></div>}
    {status === 'failed' && <ErrorState>Chart unavailable. The calculated values are available in the data table.</ErrorState>}
    <div className={minWidth ? 'analytics-plot-scroll' : undefined} role={minWidth ? 'region' : undefined}
      aria-label={minWidth ? 'Scrollable chart' : undefined} tabIndex={minWidth ? 0 : undefined}>
      <div ref={node} style={minWidth ? { minWidth } : undefined} />
    </div>
    {cellHover && hover && <div className="analytics-cell-hover" aria-hidden="true" style={{ left: hover.x, top: hover.y }}>
      <strong>{hover.cell.variables}</strong>
      <span>{hover.cell.coefficient} · {hover.cell.pairs} {hover.cell.pairs === '1' ? 'pair' : 'pairs'}</span>
      {hover.cell.reason && <span>{hover.cell.reason}</span>}
    </div>}
  </figure>
}
