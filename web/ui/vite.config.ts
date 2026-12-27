import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@shared': path.resolve(__dirname, '../../frontend/src'),
    },
    dedupe: ['react', 'react-dom', '@xyflow/react', 'lucide-react'],
  },
  server: {
    host: '127.0.0.1',
    port: 5174,
    strictPort: true,
    open: false,
    fs: {
      allow: ['../..'],
    },
    proxy: {
      '/api': 'http://127.0.0.1:8001',
    },
  },
});
