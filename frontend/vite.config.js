import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// If the backend dies mid-reply the proxy leaves the browser waiting, so close it.
const api = {
  target: "http://localhost:8000",
  configure: (proxy) =>
    proxy.on("proxyRes", (proxyRes, _req, res) =>
      proxyRes.on("close", () => {
        if (!proxyRes.complete) res.destroy();
      }),
    ),
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { "/api": api, "/mcp": "http://localhost:8000" } },
});
