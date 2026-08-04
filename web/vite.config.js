import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// `base: ''` gera caminhos relativos no index.html — o bundle funciona
// independente de onde for servido.
//
// O proxy do `dev` reproduz o que o `web_server.py` faz em produção: tudo em
// /api vai para a API real. Assim o código do front é o mesmo nos dois modos e
// nunca precisa saber o endereço da API.
export default defineConfig({
  plugins: [react()],
  base: '',
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:4600', changeOrigin: true,
                       rewrite: (p) => p.replace(/^\/api/, '') } },
  },
})
