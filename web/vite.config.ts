import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Same paths as web/nginx.conf, so `npm run dev` matches the container.
const strip = (p: string) => (path: string) => path.replace(new RegExp(`^${p}`), '')

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: {
      '/api': { target: 'http://localhost:8000', rewrite: strip('/api') },
      '/fake': { target: 'http://localhost:9000', rewrite: strip('/fake') },
    },
  },
})
