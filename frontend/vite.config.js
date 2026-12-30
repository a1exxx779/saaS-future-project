import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.js',
    // `npm run test:coverage` (CI runs it). Every source file counts, tested or not. The floors sit a point under the
    // coverage when they were set (v4 item 16, part C; it moves by a few tenths between runs, as timers fire or not)
    // and fail the run if it drops: raise them as tests are added. The logic everything else relies on (the API
    // client, the hooks, the utilities) has floors of its own.
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{js,jsx,ts,tsx}'],
      exclude: ['src/__tests__/**', 'src/test/**', 'src/main.tsx', 'src/types/**', '**/*.d.ts'],
      reporter: ['text-summary', 'json-summary', 'html'],
      reportsDirectory: './coverage',
      thresholds: {
        lines: 59,
        statements: 56,
        functions: 50,
        branches: 48,
        'src/api/**': { lines: 98, statements: 98, functions: 95, branches: 88 },
        'src/hooks/**': { lines: 95, statements: 95, functions: 95, branches: 80 },
        'src/utils/**': { lines: 98, statements: 98, functions: 98, branches: 90 },
      },
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'vendor-react': ['react', 'react-dom'],
          'vendor-xterm': ['@xterm/xterm', '@xterm/addon-fit'],
          'vendor-icons': ['lucide-react']
        }
      }
    }
  },
  server: {
    port: 3000,
    host: '0.0.0.0',
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true
      },
      '^/(docs|openapi\\.json)$': { target: 'http://127.0.0.1:8000', changeOrigin: true }
    }
  },
  preview: {
    port: 3000,
    host: '0.0.0.0',
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true
      },
      '^/(docs|openapi\\.json)$': { target: 'http://127.0.0.1:8000', changeOrigin: true }
    }
  }
})
