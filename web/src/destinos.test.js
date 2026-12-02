// O que a tela faz com a regra de destino que vem do servidor.
import { describe, expect, it } from 'vitest'

import { destinoDaEmpresa, ehFlowisp, empresasDoFormulario, idCurto } from './destinos.js'

const DESTINOS = { padrao: 'otrs', por_empresa: { 'Uai Telecom': 'flowisp' } }
const CIDADES = { Sempre: { A: 'r' }, 'Uai Telecom': { B: 'r' }, OnNet: { C: 'r' } }

describe('destinoDaEmpresa', () => {
  it('lê o mapa do servidor e cai no padrão', () => {
    expect(destinoDaEmpresa(DESTINOS, 'Uai Telecom')).toBe('flowisp')
    expect(destinoDaEmpresa(DESTINOS, 'OnNet')).toBe('otrs')
    expect(ehFlowisp(DESTINOS, 'Uai Telecom')).toBe(true)
  })

  it('sem resposta do servidor, tudo é OTRS — o lado seguro', () => {
    expect(destinoDaEmpresa(null, 'Uai Telecom')).toBe('otrs')
  })
})

describe('empresasDoFormulario', () => {
  it('normal: todas, em ordem', () => {
    expect(empresasDoFormulario({ cidadesPorEmpresa: CIDADES, destinos: DESTINOS }))
      .toEqual(['OnNet', 'Sempre', 'Uai Telecom'])
  })

  it('OTRS pausado: só quem não passa por ele', () => {
    expect(empresasDoFormulario({ cidadesPorEmpresa: CIDADES, destinos: DESTINOS, pausado: true }))
      .toEqual(['Uai Telecom'])
  })

  it('pausado e sem saber os destinos: nenhuma (não oferece empresa do OTRS)', () => {
    expect(empresasDoFormulario({ cidadesPorEmpresa: CIDADES, destinos: null, pausado: true }))
      .toEqual([])
  })

  it('aba de Notificações e Mutirões: a Uai fica de fora (só troca de postes)', () => {
    expect(empresasDoFormulario({ cidadesPorEmpresa: CIDADES, destinos: DESTINOS, comTipos: true }))
      .toEqual(['OnNet', 'Sempre'])
  })
})

describe('idCurto', () => {
  it('8 primeiros caracteres do UUID', () => {
    expect(idCurto('5b32ac53-f392-47e5-9c44-299934ef30ec')).toBe('5b32ac53')
    expect(idCurto(null)).toBe('')
  })
})
