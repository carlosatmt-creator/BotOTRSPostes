// O aviso de bundle velho só vale se ele não gritar à toa: numa tela de
// operação, alarme falso vira ruído que ninguém mais lê.
import { describe, expect, it } from 'vitest'

import { bundleDesatualizado } from './versao.js'

describe('bundle desatualizado', () => {
  it('acusa quando o bundle é de outra versão que a API', () => {
    // O caso real: deploy que esqueceu o `npm run build`. A versão no
    // cabeçalho vem da API e continuava parecendo certa.
    expect(bundleDesatualizado('1.36.0', '1.38.0')).toBe(true)
  })

  it('fica calado quando as duas batem', () => {
    expect(bundleDesatualizado('1.38.0', '1.38.0')).toBe(false)
  })

  it('fica calado em desenvolvimento', () => {
    // No `npm run dev` o Vite serve o código direto: "bundle" nem existe como
    // conceito, e acusar ali seria mentira em toda sessão de desenvolvimento.
    expect(bundleDesatualizado('dev', '1.38.0')).toBe(false)
  })

  it('fica calado sem uma das versões', () => {
    // Enquanto `/saude` não respondeu, `saude?.versao` é undefined. Acusar aí
    // faria o aviso piscar em todo carregamento de página.
    expect(bundleDesatualizado('1.38.0', undefined)).toBe(false)
    expect(bundleDesatualizado('1.38.0', '')).toBe(false)
    expect(bundleDesatualizado('', '1.38.0')).toBe(false)
  })
})
