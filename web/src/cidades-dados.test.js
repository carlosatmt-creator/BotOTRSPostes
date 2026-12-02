// A conferência de cidade repetida e a montagem do mapa enviado à API.
//
// Rodam em Node puro, sem navegador. O que se prova aqui é uma perda
// SILENCIOSA: duas linhas com a mesma cidade viram uma chave só no objeto, e a
// regional que some junto é a que decide a fila ROT do chamado filho. O
// servidor recusa repetição, mas nunca chega a ver esta — o JSON já sai
// colapsado. Sem a conferência da tela, ninguém recusa nada.
import { describe, expect, it } from 'vitest'

import { cidadesRepetidas, comEmpresasDeDestino, montarMapaCidades } from './cidades-dados.js'

describe('cidades repetidas', () => {
  it('não acusa nada numa lista sem repetição', () => {
    expect(cidadesRepetidas([
      { cidade: 'Patos de Minas', regional: 'Alto Paranaíba' },
      { cidade: 'Divinópolis', regional: 'Centro Oeste' },
    ])).toEqual([])
  })

  it('acha a repetição de grafia idêntica', () => {
    expect(cidadesRepetidas([
      { cidade: 'Patos de Minas', regional: 'Alto Paranaíba' },
      { cidade: 'Patos de Minas', regional: 'Centro Oeste' },
    ])).toEqual(['Patos de Minas'])
  })

  it('acha a repetição que só difere em espaço ou caixa', () => {
    // É a mais perigosa das três, porque a tabela mostra duas linhas visivelmente
    // diferentes. No objeto, `'patos '.trim().toLowerCase()` é a mesma chave.
    expect(cidadesRepetidas([
      { cidade: 'Patos de Minas', regional: 'Alto Paranaíba' },
      { cidade: '  patos de minas  ', regional: 'Centro Oeste' },
    ])).toEqual(['patos de minas'])
  })

  it('nomeia cada cidade uma vez só, mesmo repetida três vezes', () => {
    // A mensagem lista o que ela devolve. "Uberaba, Uberaba" leria como duas
    // cidades diferentes com o mesmo nome.
    const r = cidadesRepetidas([
      { cidade: 'Uberaba' }, { cidade: 'Uberaba' }, { cidade: 'Uberaba' },
    ])
    expect(r).toEqual(['Uberaba'])
  })

  it('linha em branco não é repetição de nada', () => {
    // Cada clique em "Acrescentar cidade" cria uma linha vazia. Duas delas
    // acusariam repetição de "" e travariam o salvamento sem motivo.
    expect(cidadesRepetidas([
      { cidade: '' }, { cidade: '   ' }, { cidade: undefined },
      { cidade: 'Araxá' },
    ])).toEqual([])
  })

  it('preserva a grafia digitada, para o operador achar a linha na tela', () => {
    // A normalização serve para COMPARAR, não para exibir. Devolver a chave
    // normalizada mandaria o operador procurar "são gotardo" numa tabela que
    // mostra "São Gotardo".
    expect(cidadesRepetidas([
      { cidade: 'São Gotardo' }, { cidade: ' São Gotardo ' },
    ])).toEqual(['São Gotardo'])
  })
})

describe('mapa enviado à API', () => {
  it('monta cidade → regional na ordem das linhas', () => {
    expect(montarMapaCidades([
      { cidade: 'Patos de Minas', regional: 'Alto Paranaíba' },
      { cidade: 'Araxá', regional: 'Alto Paranaíba' },
    ])).toEqual({ 'Patos de Minas': 'Alto Paranaíba', 'Araxá': 'Alto Paranaíba' })
  })

  it('apara os espaços dos dois lados', () => {
    // A cidade vira CHAVE de um JSON que o núcleo compara com o texto do
    // formulário. Um espaço à direita faz "cidade não cadastrada" numa cidade
    // que está bem ali na lista.
    expect(montarMapaCidades([{ cidade: '  Uberaba  ', regional: '  Triângulo  ' }]))
      .toEqual({ Uberaba: 'Triângulo' })
  })

  it('descarta a linha sem cidade', () => {
    expect(montarMapaCidades([
      { cidade: 'Araxá', regional: 'Alto Paranaíba' },
      { cidade: '', regional: 'Sobrou de um clique em Acrescentar' },
      { cidade: '   ', regional: '' },
    ])).toEqual({ 'Araxá': 'Alto Paranaíba' })
  })

  it('MANTÉM a cidade sem regional, de propósito', () => {
    // Engolir a linha aqui esconderia justamente a condição que o servidor
    // avisa: regional sem fila ROT mapeada faz a automação parar DEPOIS de
    // criar o chamado pai. O aviso só chega se o campo vazio for enviado.
    expect(montarMapaCidades([{ cidade: 'Nova Serrana', regional: '' }]))
      .toEqual({ 'Nova Serrana': '' })
    expect(montarMapaCidades([{ cidade: 'Nova Serrana' }]))
      .toEqual({ 'Nova Serrana': '' })
  })

  it('lista vazia vira mapa vazio, não erro', () => {
    expect(montarMapaCidades([])).toEqual({})
  })
})

describe('comEmpresasDeDestino', () => {
  const DESTINOS = { padrao: 'otrs', por_empresa: { 'Uai Telecom': 'flowisp' } }

  it('a Uai aparece vazia para receber a primeira cidade', () => {
    expect(comEmpresasDeDestino({ OnNet: { A: 'r' } }, DESTINOS))
      .toEqual({ 'Uai Telecom': {}, OnNet: { A: 'r' } })
  })

  it('quem já tem cidades fica como veio', () => {
    const cidades = { 'Uai Telecom': { Paracatu: 'Noroeste' } }
    expect(comEmpresasDeDestino(cidades, DESTINOS)).toEqual(cidades)
  })

  it('sem destinos, nada muda', () => {
    expect(comEmpresasDeDestino({ OnNet: {} }, null)).toEqual({ OnNet: {} })
  })
})
