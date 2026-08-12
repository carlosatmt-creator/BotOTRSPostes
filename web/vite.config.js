import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// A versão sai do arquivo `VERSION` da raiz — o MESMO que a API lê. Carimbá-la
// no bundle é o que permite a tela comparar as duas e perceber que um deploy
// esqueceu o `npm run build`: sem isso o cabeçalho mostra a versão da API e
// parece certo com o front velho na tela.
//
// Se o arquivo faltar, o build NÃO inventa um número: fica "dev", e a tela
// trata "dev" como "não sei" e não acusa nada. Alarme falso em tela de operação
// vira ruído que ninguém mais lê.
function versaoDoProjeto() {
  try {
    const caminho = fileURLToPath(new URL('../VERSION', import.meta.url))
    return readFileSync(caminho, 'utf-8').trim() || 'dev'
  } catch {
    return 'dev'
  }
}

// `base: ''` gera caminhos relativos no index.html — o bundle funciona
// independente de onde for servido.
//
// O proxy do `dev` reproduz o que o `web_server.py` faz em produção: tudo em
// /api vai para a API real. Assim o código do front é o mesmo nos dois modos e
// nunca precisa saber o endereço da API.
export default defineConfig({
  // O Tailwind v4 se configura no PRÓPRIO CSS (`@theme` em estilos.css), não
  // num tailwind.config.js. O plugin abaixo é o que varre o JSX e gera só as
  // classes usadas — por isso nada de `cdn.tailwindcss.com`, que serve para
  // protótipo: ele baixa o Tailwind inteiro em tempo de execução e depende de
  // internet, coisa que um sistema self-hosted não pode assumir.
  plugins: [tailwindcss(), react()],
  base: '',
  define: {
    __VERSAO_BUILD__: JSON.stringify(versaoDoProjeto()),
  },
  server: {
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:4600', changeOrigin: true,
                       rewrite: (p) => p.replace(/^\/api/, '') } },
  },
})
