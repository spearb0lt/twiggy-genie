import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Keep the browser's Host header, or the API sees every request as cross-site.
const api = { target: "http://127.0.0.1:8000", changeOrigin: false };
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": api, "/mcp": api, "/authorize": api, "/token": api, "/register": api, "/.well-known": api } },
});
