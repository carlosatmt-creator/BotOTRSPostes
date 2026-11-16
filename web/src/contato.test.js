// O link do aviso de pausa: um número errado ou um texto mal codificado
// mandaria quem tem interesse para lugar nenhum, e ninguém perceberia.
import { describe, expect, it } from 'vitest'

import { LINK_WHATSAPP_CARLOS, MENSAGEM_INTERESSE } from './contato.js'

describe('LINK_WHATSAPP_CARLOS', () => {
  it('abre a conversa com o Carlos, com DDI 55 e DDD 34', () => {
    const url = new URL(LINK_WHATSAPP_CARLOS)
    expect(url.origin).toBe('https://wa.me')
    expect(url.pathname).toBe('/5534999162531')
  })

  it('leva a mensagem inteira, com acentos, sem cortar na vírgula', () => {
    const url = new URL(LINK_WHATSAPP_CARLOS)
    expect(url.searchParams.get('text')).toBe(MENSAGEM_INTERESSE)
    expect(MENSAGEM_INTERESSE).toBe(
      'Olá, tenho interesse no desenvolvimento de um novo sistema de automação.')
  })
})
