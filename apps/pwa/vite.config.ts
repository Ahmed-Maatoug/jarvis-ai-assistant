import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import basicSsl from '@vitejs/plugin-basic-ssl'
import { VitePWA } from 'vite-plugin-pwa'

/* HTTPS is on by default because browsers only grant getUserMedia (and
   installable-PWA status) on a secure origin, and `localhost` is the only
   plaintext origin that counts — so over LAN the phone needs TLS or the mic
   button silently does nothing. The cert is self-signed: you accept the
   warning once per device. Set JARVIS_HTTP=1 to opt out.                    */
const useHttps = process.env.JARVIS_HTTP !== '1'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    ...(useHttps ? [basicSsl()] : []),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['favicon.svg'],
      manifest: {
        name: 'JARVIS',
        short_name: 'JARVIS',
        description: 'Personal AI assistant console',
        theme_color: '#00121a',
        background_color: '#00060a',
        display: 'fullscreen',
        orientation: 'any',
        start_url: '/',
        icons: [
          { src: 'icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: 'icon-512.png', sizes: '512x512', type: 'image/png' },
          { src: 'icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        // three.js bundles are large; raise the precache ceiling.
        maximumFileSizeToCacheInBytes: 6 * 1024 * 1024,
        globPatterns: ['**/*.{js,css,html,svg,png,woff2}'],
      },
    }),
  ],
  server: {
    host: true, // bind 0.0.0.0 so the phone can reach it over LAN
    port: 5173,
    strictPort: true,
    // Vite terminates TLS and proxies plaintext to core on loopback, so core
    // stays bound to 127.0.0.1 and is never directly exposed to the network.
    proxy: {
      '/ws': { target: 'ws://127.0.0.1:8765', ws: true },
      // /api carries speech-to-text uploads; without it the phone's mic 404s.
      '/api': { target: 'http://127.0.0.1:8765', changeOrigin: true },
      '/admin': { target: 'http://127.0.0.1:8765', changeOrigin: true },
    },
  },
  build: {
    target: 'es2020',
    chunkSizeWarningLimit: 1500,
  },
})
