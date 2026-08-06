// A versão do BUNDLE, carimbada pelo Vite a partir do arquivo `VERSION` da
// raiz — o mesmo que a API lê. Ver `vite.config.js`.
//
// Por que isto existe: o cabeçalho mostra a versão vinda de `/saude`, ou seja,
// a da API. Se um deploy esquecer o `npm run build`, o servidor fica com o
// bundle antigo e a tela continua exibindo o número novo — parecendo certa.
// Comparando as duas, a própria tela denuncia o esquecimento.
export const VERSAO_BUNDLE =
  typeof __VERSAO_BUILD__ === 'string' ? __VERSAO_BUILD__ : 'dev'

/**
 * O bundle na tela é mais velho que a API?
 *
 * Só acusa quando tem certeza: sem uma das duas versões, ou em `dev` (onde o
 * Vite serve o código direto e "bundle" nem existe como conceito), fica
 * calado. Alarme falso em tela de operação vira ruído que ninguém mais lê.
 */
export function bundleDesatualizado(versaoBundle, versaoApi) {
  if (!versaoBundle || !versaoApi) return false
  if (versaoBundle === 'dev') return false
  return versaoBundle !== versaoApi
}
