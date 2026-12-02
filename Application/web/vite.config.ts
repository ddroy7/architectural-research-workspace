import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the interface on :5173 and forwards /api to the Python server
// (start it with: python3 Application/server/main.py --dev --no-browser).
export default defineConfig({
  plugins: [react()],
  build: { outDir: "dist", emptyOutDir: true, target: "es2022", chunkSizeWarningLimit: 3000 },
  server: { proxy: { "/api": "http://127.0.0.1:8710" } },
});
