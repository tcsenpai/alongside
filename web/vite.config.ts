import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { defineConfig } from "vite";
import path from "node:path";

const target = process.env.CC_SERVER ?? "http://localhost:8000";
export default defineConfig({
  plugins: [react(), tailwind()],
  resolve: { alias: { "@shared": path.resolve(__dirname, "../shared") } },
  server: { proxy: { "/api": target, "/ws": { target, ws: true } } },
});
