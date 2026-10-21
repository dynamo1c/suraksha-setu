import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the dashboard talks to the API through Vite's proxy, so the
// browser only ever sees one origin (no CORS trouble) and the same code works
// when the dashboard is later served next to the API.
const API = process.env.API_URL || 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  // MapLibre 6 loads its web worker relative to its own module file; Vite's
  // dependency pre-bundling moves that file and the worker then fails to load.
  optimizeDeps: { exclude: ['maplibre-gl'] },
  server: {
    port: 5173,
    host: true,              // reachable from phones on the same Wi-Fi (the shelter desk page /desk)
    proxy: {
      '/api': {
        target: API,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('error', (err) => {
            // absorb socket hangup / connection reset errors during dev polling
            if (err?.code !== 'ECONNRESET') console.warn('[vite-proxy] api error:', err?.message || err)
          })
        },
      },
      '/ws': {
        target: API.replace(/^http/, 'ws'),
        ws: true,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('error', (err) => {
            // absorb WS client disconnects
            if (err?.code !== 'ECONNRESET') console.warn('[vite-proxy] ws error:', err?.message || err)
          })
        },
      },
    },
  },
})
