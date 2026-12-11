import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Vite runs this file in Node; declared here instead of adding @types/node.
declare const process: { env: Record<string, string | undefined> };

// The API's port: API_PORT, default 8001 (8000 is left for Google sign-in). Keep in step with scripts/run-api.mjs.
export const apiPort = process.env.API_PORT || '8001';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Requests to /api go to the local Python API.
    proxy: { '/api': `http://localhost:${apiPort}` },
  },
});
