import { readFileSync } from "node:fs";
import { join } from "node:path";
import process from "node:process";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const host = process.env.TAURI_DEV_HOST;

// In a plain browser (npm run dev) the UI talks to the daemon through /daemon, and this proxy adds
// the API token the daemon wrote to its data folder. Inside Tauri the app reads the token itself.
function daemonToken(): string {
  const data = process.env.EXPLAINER_MEDIA_DATA ?? join(process.env.LOCALAPPDATA ?? ".", "explainer-media");
  try {
    return readFileSync(join(data, "api-token"), "utf8").trim();
  } catch {
    return "";
  }
}

export default defineConfig(() => ({
  plugins: [react()],
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    host: host || false,
    hmr: host ? { protocol: "ws", host, port: 1421 } : undefined,
    watch: { ignored: ["**/src-tauri/**"] },
    proxy: {
      "/daemon": {
        target: "http://127.0.0.1:3196",
        changeOrigin: true,
        rewrite: (path: string) => path.replace(/^\/daemon/, ""),
        configure: (proxy: any) => {
          proxy.on("proxyReq", (req: any) => req.setHeader("X-Explainer-Token", daemonToken()));
          proxy.on("error", (_err: unknown, _req: unknown, res: any) => {
            res.writeHead?.(503, { "Content-Type": "application/json" });
            res.end?.(JSON.stringify({ error: "daemon offline", offline: true }));
          });
        },
      },
    },
  },
}));
