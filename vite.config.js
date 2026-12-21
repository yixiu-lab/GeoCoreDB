import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  root: 'frontend',
  base: '/static/',
  plugins: [vue()],
  build: {
    outDir: '../static',
    emptyOutDir: false,
    assetsDir: 'assets',
  },
})
