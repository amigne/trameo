/**
 * The module as installed at runtime (#108): one ES module, `dist/index.js`. Trameo
 * provides React and the module API (TipTap with it): they are never bundled.
 */
import { defineConfig } from "vite";

export default defineConfig({
  build: {
    lib: { entry: "src/index.tsx", formats: ["es"], fileName: () => "index.js" },
    cssCodeSplit: false,
    rollupOptions: {
      external: ["react", "react/jsx-runtime", "react-dom", "@trameo/module-api"],
      // "use client" of bundled libraries means nothing outside a React server.
      onwarn(warning, warn) {
        if (warning.code !== "MODULE_LEVEL_DIRECTIVE") warn(warning);
      },
    },
  },
});
