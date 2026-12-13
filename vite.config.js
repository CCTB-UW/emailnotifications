const { resolve } = require("path");
import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      "~": resolve(__dirname, "./node_modules/"),
      core: resolve(__dirname, "../../themes/core/assets/js/"),
      vue: "@vue/compat",
      "@core-beta": resolve(__dirname, "../../themes/core-beta/assets/js")
    }
  },
  build: {
    manifest: "manifest.json",
    outDir: "staticAssets",
    rollupOptions: {
      output: {
        manualChunks: {
          echarts: ["echarts", "zrender"]
        }
      },
      input: {
        "js/config" : resolve(__dirname,"assets/js/config.js"),
        "js/user" : resolve(__dirname,"assets/js/user.js"),
        "js/users" : resolve(__dirname,"assets/js/users.js"),
      }
    }
  }
});
