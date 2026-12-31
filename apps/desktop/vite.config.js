import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The runner only answers its own host name, so the dev server has to speak to it as 127.0.0.1:47800.
const runner = { target: 'http://127.0.0.1:47800', changeOrigin: true, headers: { origin: 'http://127.0.0.1:47800' } }
export default defineConfig({
  plugins: [react()],
  server: { host: '127.0.0.1', proxy: { '/api': runner, '/files': runner } },
})
