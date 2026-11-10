// Quais abas cada papel vê. A segurança é do proxy; isto prova que a tela não
// oferece ao usuário comum uma aba que o servidor vai recusar.
import { describe, expect, it } from 'vitest'

import { ABAS_DO_OPERADOR, abaEfetiva, abasVisiveis } from './papeis.js'

const ABAS = ['formulario', 'notificacoes', 'agendados', 'historico', 'fechamento',
  'config', 'changelog'].map((id) => ({ id }))

describe('abasVisiveis', () => {
  it('usuário comum vê só Troca de Postes, Agendados e Histórico', () => {
    expect(abasVisiveis(ABAS, 'operador').map((a) => a.id))
      .toEqual(['formulario', 'agendados', 'historico'])
  })

  it('admin vê todas', () => {
    expect(abasVisiveis(ABAS, 'admin')).toHaveLength(7)
  })

  it('papel desconhecido ou ausente fica com o mínimo, nunca com tudo', () => {
    expect(abasVisiveis(ABAS, undefined).map((a) => a.id)).toEqual(ABAS_DO_OPERADOR)
    expect(abasVisiveis(ABAS, 'Admin').map((a) => a.id)).toEqual(ABAS_DO_OPERADOR)
  })
})

describe('abaEfetiva', () => {
  it('aba de admin vira a primeira para o usuário comum', () => {
    expect(abaEfetiva('config', ABAS, 'operador')).toBe('formulario')
    expect(abaEfetiva('historico', ABAS, 'operador')).toBe('historico')
    expect(abaEfetiva('config', ABAS, 'admin')).toBe('config')
  })
})
