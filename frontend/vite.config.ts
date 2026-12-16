import { statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import type { Plugin } from 'vite'
import { defineConfig } from 'vitest/config'

const operatorFamilies = [
  { name: 'General Sans', file: 'general-sans.woff2', weight: '200 700' },
  { name: 'Switzer', file: 'switzer.woff2', weight: '100 900' },
]

function operatorFonts(): Plugin {
  return {
    name: 'refyn-operator-fonts',
    transformIndexHtml() {
      const declarations = operatorFamilies.flatMap(({ name, file, weight }) => {
        const url = '/fonts/operator/' + file
        const path = fileURLToPath(new URL('./public' + url, import.meta.url))
        if (!statSync(path, { throwIfNoEntry: false })?.isFile()) return []
        return [`@font-face{font-family:'${name}';src:url('${url}') format('woff2');font-weight:${weight};font-display:swap}`]
      })
      return declarations.length ? [{ tag: 'style', children: declarations.join('\n'), injectTo: 'head' }] : []
    },
  }
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'REFYN_')

  return {
    plugins: [react(), tailwindcss(), operatorFonts()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api/v1': env.REFYN_BACKEND_URL || 'http://127.0.0.1:8000',
      },
    },
    // Bound concurrent DOM instances on memory-constrained development machines.
    test: { environment: 'jsdom', maxWorkers: 2 },
  }
})
