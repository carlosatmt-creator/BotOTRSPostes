import { describe, expect, it } from 'vitest'
import {
  TIPOS_DA_ABA_NOTIFICACOES, TIPO_MUTIRAO, TIPO_NOTIFICACAO, TIPO_TROCA_POSTES,
  perfilDoTipo, validarFormulario,
} from './tipos-servico.js'

const ok = { cidade: 'Nova Ponte', assunto: 'Troca de postes na rua X', localizacao: 'link' }

describe('perfilDoTipo', () => {
  it('troca de postes tem horário, quantidade e origem', () => {
    const p = perfilDoTipo(TIPO_TROCA_POSTES)
    expect(p.temHorario).toBe(true)
    expect(p.temQtdPostes).toBe(true)
    expect(p.temOrigem).toBe(true)
    expect(p.agendavel).toBe(true)
  })

  it('notificação não tem horário nem quantidade, e não se agenda', () => {
    const p = perfilDoTipo(TIPO_NOTIFICACAO)
    expect(p.temHorario).toBe(false)
    expect(p.temQtdPostes).toBe(false)
    // O que a distingue do mutirão: a data é um prazo, então o chamado sai na
    // hora. Oferecer agendamento aqui deixaria o operador comer o prazo sem
    // perceber.
    expect(p.agendavel).toBe(false)
  })

  it('mutirão tem horário mas não quantidade, e se agenda', () => {
    const p = perfilDoTipo(TIPO_MUTIRAO)
    expect(p.temHorario).toBe(true)
    expect(p.temQtdPostes).toBe(false)
    expect(p.agendavel).toBe(true)
  })

  it('cada tipo tem seu rótulo de data', () => {
    expect(perfilDoTipo(TIPO_TROCA_POSTES).rotuloData).toBe('Data da troca de postes')
    expect(perfilDoTipo(TIPO_NOTIFICACAO).rotuloData).toBe('Data máxima para responder a notificação')
    expect(perfilDoTipo(TIPO_MUTIRAO).rotuloData).toBe('Data do mutirão')
  })

  it('tipo desconhecido cai em troca de postes, como no backend', () => {
    expect(perfilDoTipo('inventado')).toEqual(perfilDoTipo(TIPO_TROCA_POSTES))
    expect(perfilDoTipo(undefined)).toEqual(perfilDoTipo(TIPO_TROCA_POSTES))
  })

  it('a aba oferece só notificação e mutirão', () => {
    // Troca de postes tem aba própria, com campos que estes não têm.
    expect(TIPOS_DA_ABA_NOTIFICACOES).toEqual([TIPO_NOTIFICACAO, TIPO_MUTIRAO])
  })
})

describe('validarFormulario', () => {
  it('aceita o preenchimento mínimo', () => {
    expect(validarFormulario(TIPO_NOTIFICACAO, ok)).toEqual([])
  })

  it('cobra cidade, assunto e localização em qualquer tipo', () => {
    const vazio = { cidade: '', assunto: 'abc', localizacao: '  ' }
    expect(validarFormulario(TIPO_MUTIRAO, vazio)).toHaveLength(3)
  })

  it('cobra data e hora quando o agendamento está marcado', () => {
    const p = validarFormulario(TIPO_MUTIRAO, { ...ok, agendar: true })
    expect(p).toContain('Escolha a data e a hora do agendamento.')
  })

  it('recusa agendamento no passado', () => {
    const p = validarFormulario(TIPO_MUTIRAO, {
      ...ok, agendar: true, dataAg: '2020-01-01', horaAg: '08:00',
    })
    expect(p).toContain('O agendamento está no passado. Escolha data e hora futuras.')
  })

  it('não cobra agendamento de quem não pode agendar', () => {
    // Notificação vai para a fila na hora. Se um `agendar: true` residual
    // sobrevivesse à troca de tipo, cobrar data travaria o envio de um
    // formulário que está correto.
    expect(validarFormulario(TIPO_NOTIFICACAO, { ...ok, agendar: true })).toEqual([])
  })
})
