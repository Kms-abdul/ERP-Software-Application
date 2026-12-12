import { defineConfig, loadEnv, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import fs from 'fs';

// Stamps a unique build id into dist/sw.js so every deployment ships a new
// service worker (which then purges the previous static cache). Only the
// copied public/sw.js in the build output is touched.
const swBuildId = (): Plugin => ({
  name: 'sw-build-id',
  apply: 'build',
  writeBundle(options) {
    const swPath = path.resolve(options.dir || 'dist', 'sw.js');
    if (!fs.existsSync(swPath)) return;
    const buildId = Date.now().toString(36);
    fs.writeFileSync(swPath, fs.readFileSync(swPath, 'utf8').replace(/__BUILD_ID__/g, buildId));
  },
});

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');

  return {
    base: '/', // 🔥 VERY IMPORTANT FOR NGINX ROOT SERVING

    plugins: [react(), swBuildId()],

    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },

    server: {
      port: 5173,
      host: true,
      proxy: {
        '/api': {
          target: 'http://localhost:5000',
          changeOrigin: true,
          secure: false,
        },
        '/uploads': {
          target: 'http://localhost:5000',
          changeOrigin: true,
          secure: false,
        },
        '/Media': {
          target: 'http://localhost:5000',
          changeOrigin: true,
          secure: false,
        },
      },
    },

    build: {
      outDir: 'dist',
      sourcemap: mode === 'development',
      rollupOptions: {
        output: {
          manualChunks: {
            vendor: ['react', 'react-dom', 'axios'],
            ui: ['react-router-dom', 'react-hook-form', 'yup'],
          },
        },
      },
    },

    define: {
      'import.meta.env.VITE_API_URL': JSON.stringify(env.VITE_API_URL || ''),
    },
  };
});
