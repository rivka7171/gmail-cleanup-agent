import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev:   npm run dev      (proxies /api to the Python server on :8765)
// Build: npm run build    (emits straight into ../agent/static, served by FastAPI / the .exe)
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8765" } },
  build: { outDir: "../agent/static", emptyOutDir: true },
});
