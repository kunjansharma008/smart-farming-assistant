import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: process.env.FARM_PAGES_BASE || '/',
  plugins: [react()],
  server: { proxy: { '/api': process.env.FARM_API_PROXY || 'http://127.0.0.1:8000' } }
})
