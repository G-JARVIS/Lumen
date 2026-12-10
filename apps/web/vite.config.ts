import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

/**
 * Framework code changes far less often than app code, so it gets its own long-cached chunks:
 * an app deploy then re-downloads only the (small) entry and the routes that changed.
 * Everything else, including chart libraries, stays with the lazy route that imports it.
 */
const VENDOR_CHUNKS: Record<string, RegExp> = {
  'vendor-react': /[\\/]node_modules[\\/](react|react-dom|scheduler|react-router)[\\/]/,
  'vendor-query':
    /[\\/]node_modules[\\/](@tanstack[\\/](query-core|react-query)|openapi-fetch)[\\/]/,
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '0.0.0.0',
    port: 5173,
  },
  preview: {
    host: '0.0.0.0',
    port: 4173,
    // Same-origin API for `vite preview` (Lighthouse, E2E against a production build): the API's
    // CORS allow-list only has the dev origin, so preview proxies instead of widening CORS.
    proxy: { '/api': 'http://localhost:8000' },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          for (const [name, re] of Object.entries(VENDOR_CHUNKS)) if (re.test(id)) return name;
          return undefined;
        },
      },
    },
  },
});
