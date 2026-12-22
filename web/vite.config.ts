import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = "http://127.0.0.1:8000";
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": api, "/mcp": api, "/authorize": api, "/token": api, "/register": api, "/.well-known": api } },
});
