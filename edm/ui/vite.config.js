import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// base: './' —— file:// 协议下必须使用相对路径资源
export default defineConfig({
  base: './',
  plugins: [vue()],
  server: {
    port: 5173
  },
  build: {
    outDir: 'dist'
  }
})
