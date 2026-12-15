import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/v1": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/ux": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/auth": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/proposals": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/mhi": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/state": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/sites": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/stations": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/ev": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/data": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/admin": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/recommend": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/gaps": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/compliance": { target: "http://127.0.0.1:8000", changeOrigin: true },
    },
  },
});
