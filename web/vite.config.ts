import { defineConfig } from 'vite';
import { fileURLToPath } from 'node:url';
export default defineConfig({
  base: '/simulation/',
  build: {
    outDir: '../src/uvyazka/viewer', emptyOutDir: true, chunkSizeWarningLimit: 750,
    rollupOptions: {
      input: {
        index: fileURLToPath(new URL('index.html', import.meta.url)),
        'specification-editor': fileURLToPath(new URL('src/specification-editor.ts', import.meta.url)),
      },
      preserveEntrySignatures: 'exports-only',
      output: { entryFileNames: chunk => chunk.name === 'specification-editor' ? 'assets/specification-editor.js' : 'assets/[name]-[hash].js' },
    },
  },
});
