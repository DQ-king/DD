import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8901' } },
  build: {
    rollupOptions: {
      output: { manualChunks: { ui: ['antd/es/select', 'antd/es/drawer', 'antd/es/modal'] } },
    },
  },
})
