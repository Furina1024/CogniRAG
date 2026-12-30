import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { viteStaticCopy } from "vite-plugin-static-copy";
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    viteStaticCopy({
      targets: ["cmaps", "standard_fonts", "wasm", "iccs"].map((name) => ({
        src: "node_modules/pdfjs-dist/" + name,
        dest: "pdf",
        rename: { stripBase: 2 },
      })),
    }),
  ],
  optimizeDeps: {
    include: [
      "pdfjs-dist",
      "react-markdown",
      "remark-gfm",
      "remark-math",
      "rehype-katex",
    ],
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
  build: { target: "es2022" },
});
