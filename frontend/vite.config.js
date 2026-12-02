// Vite = the dev server + build tool. The React plugin lets it understand JSX.
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true }, // must match CORS_ORIGINS in subscription-service
});
