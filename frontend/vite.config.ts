import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';

const proxy = { '/api': 'http://127.0.0.1:5188' };
export default defineConfig({
  plugins: [vue()],
  base: './',
  server: { port: 5187, strictPort: true, proxy },
  preview: { proxy },
});
