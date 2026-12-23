import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/layers": "http://127.0.0.1:8000",
    },
  },
  worker: { format: "es" },
  build: {
    // MapLibre (~1 MB minified) stays in the main chunk: split out, its worker fails to load.
    chunkSizeWarningLimit: 1200,
    // Vendor libraries in their own chunks so app changes do not invalidate them.
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "echarts", test: /node_modules[\\/](echarts|zrender)/ },
            { name: "react", test: /node_modules[\\/](react|react-dom|react-aria|react-aria-components|react-stately|@react-aria|@react-stately|@react-types|@internationalized|@swc)/ },
          ],
        },
      },
    },
  },
});
