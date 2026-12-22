import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Built into dist/, which main.py serves at http://127.0.0.1:8000/.
export default defineConfig({
  plugins: [react()],
  base: './',
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 4000 },
  server: { port: 5173 },
});
