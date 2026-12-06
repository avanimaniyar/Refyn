declare module 'plotly.js-cartesian-dist-min' {
  const plotly: {
    newPlot(element: HTMLElement, traces: Record<string, unknown>[], layout: Record<string, unknown>, config: Record<string, unknown>): Promise<HTMLElement>
    purge(element: HTMLElement): void
    Plots: { resize(element: HTMLElement): Promise<void> }
  }
  export default plotly
}
