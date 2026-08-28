import { describe, expect, it } from 'vitest'

import { montarNotificacoes } from './notificacoes-dados.js'

// Este payload decide QUEM RECEBE WHATSAPP quando um chamado nasce. O que ele
// erra não aparece na tela: um nome com espaço sobrando vira uma chave que a
// API não reconhece, uma linha incompleta salva pela metade, um `ativo`
// invertido cala um supervisor. O efeito só aparece na obra, quando alguém não
// foi avisado — que é exatamente o alarme "chamado criado sem avisar ninguém".
const VAZIO = { enviar_supervisor: true, por_regional: {}, copia_fixa: null }

describe('montarNotificacoes', () => {
  it('apara nome e número do supervisor', () => {
    const r = montarNotificacoes(VAZIO, [{ nome: '  Rafael  ', numero: ' 5534999 ', ativo: true }], [])

    expect(Object.keys(r.supervisores)).toEqual(['Rafael'])
    expect(r.supervisores.Rafael).toEqual({ numero: '5534999', ativo: true })
  })

  it('descarta supervisor sem nome, mas não o sem número', () => {
    const r = montarNotificacoes(
      VAZIO,
      [{ nome: '   ', numero: '5534999', ativo: true },
       { nome: 'Rafael', numero: '', ativo: true }],
      [],
    )

    // Sem nome não há como referenciá-lo em por_regional/por_cidade: a linha é
    // lixo. Sem número, a API é quem recusa — e com mensagem melhor que a tela.
    expect(Object.keys(r.supervisores)).toEqual(['Rafael'])
  })

  it('preserva o ativo=false em vez de tratar como ausente', () => {
    const r = montarNotificacoes(VAZIO, [{ nome: 'Rafael', numero: '5534999', ativo: false }], [])

    expect(r.supervisores.Rafael.ativo).toBe(false)
    expect('Rafael' in r.supervisores).toBe(true)  // desativado ≠ removido
  })

  it('descarta exceção por cidade incompleta', () => {
    const r = montarNotificacoes(VAZIO, [], [
      { cidade: 'Patos de Minas', supervisor: 'Rafael' },
      { cidade: 'Uberaba', supervisor: '' },
      { cidade: '', supervisor: 'Rafael' },
    ])

    expect(r.por_cidade).toEqual({ 'Patos de Minas': 'Rafael' })
  })

  it('descarta regional sem supervisor', () => {
    const r = montarNotificacoes(
      { ...VAZIO, por_regional: { 'Alto Paranaíba': 'Rafael', 'Sul de Minas': '' } }, [], [])

    expect(r.por_regional).toEqual({ 'Alto Paranaíba': 'Rafael' })
  })

  it('mantém a cópia fixa quando ela existe', () => {
    const copia = { ativo: true, nome: 'Plantão', numero: '5534900' }
    expect(montarNotificacoes({ ...VAZIO, copia_fixa: copia }, [], []).copia_fixa).toEqual(copia)
  })

  it('inventa uma cópia fixa DESLIGADA quando não há', () => {
    // O padrão precisa vir desligado: ligada sem número, a API recusaria o
    // salvamento inteiro por causa de um campo que ninguém preencheu.
    expect(montarNotificacoes(VAZIO, [], []).copia_fixa)
      .toEqual({ ativo: false, nome: 'Cópia fixa', numero: '' })
  })

  it('normaliza enviar_supervisor para booleano', () => {
    expect(montarNotificacoes({ ...VAZIO, enviar_supervisor: undefined }, [], []).enviar_supervisor)
      .toBe(false)
  })
})
