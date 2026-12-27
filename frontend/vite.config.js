import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        // P2-7：按框架/图表/Markdown 拆出独立长缓存 vendor chunk，消除 >500KB 首屏巨包
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          if (id.includes('recharts') || id.includes('d3-')) return 'vendor-charts'
          if (id.includes('react-markdown') || id.includes('remark-') || id.includes('micromark')) {
            return 'vendor-markdown'
          }
          if (
            id.includes('@tanstack/react-query') ||
            id.includes('axios') ||
            id.includes('zustand')
          ) {
            return 'vendor-data'
          }
          if (
            id.includes('react-dom') ||
            id.includes('react-router') ||
            id.includes('/react/') ||
            id.includes('/clsx/')
          ) {
            return 'vendor-react'
          }
          return undefined
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
