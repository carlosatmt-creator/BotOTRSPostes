// Regras de visibilidade da sessão.
//
// Nenhuma destas funções PROTEGE nada — quem protege é o `web_server.py`. Elas
// decidem o que a tela mostra, e o que se testa aqui é que erram para o lado
// seguro: na dúvida, não mostrar.
import { describe, expect, it } from 'vitest'

import { ehAdmin, subAbaInicial, subAbasVisiveis } from './sessao.js'

const ADMIN = { autenticado: true, usuario: 'chefe', papel: 'admin' }
const OPERADOR = { autenticado: true, usuario: 'joao', papel: 'operador' }

describe('ehAdmin', () => {
  it('reconhece o administrador', () => {
    expect(ehAdmin(ADMIN)).toBe(true)
  })

  it('erra para NÃO em tudo que não for claramente admin', () => {
    // Cada um destes já apareceu como estado real da tela: antes de `/auth/eu`
    // responder, depois do logout, ou com a sessão expirada no meio do uso.
    expect(ehAdmin(OPERADOR)).toBe(false)
    expect(ehAdmin({ autenticado: false })).toBe(false)
    expect(ehAdmin(null)).toBe(false)
    expect(ehAdmin(undefined)).toBe(false)
    expect(ehAdmin({})).toBe(false)
    expect(ehAdmin({ papel: 'admin' })).toBe(false)   // sem `autenticado`
    expect(ehAdmin({ autenticado: true, papel: 'ADMIN' })).toBe(false)
  })
})

describe('sub-abas de Configurações', () => {
  it('o operador não vê Parâmetros do .env nem Usuários', () => {
    const ids = subAbasVisiveis(OPERADOR).map((a) => a.id)

    expect(ids).not.toContain('parametros')
    expect(ids).not.toContain('usuarios')
  })

  it('o operador continua com Cidades e Notificações', () => {
    // Só os Parâmetros foram restringidos. Tirar o resto seria inventar uma
    // limitação que ninguém pediu — o operador precisa cadastrar cidade.
    expect(subAbasVisiveis(OPERADOR).map((a) => a.id)).toEqual(['cidades', 'notificacoes'])
  })

  it('o admin vê todas', () => {
    expect(subAbasVisiveis(ADMIN).map((a) => a.id))
      .toEqual(['parametros', 'cidades', 'notificacoes', 'usuarios'])
  })

  it('sem sessão não vê nada restrito', () => {
    expect(subAbasVisiveis(null).map((a) => a.id)).toEqual(['cidades', 'notificacoes'])
  })
})

describe('sub-aba inicial', () => {
  it('para o admin abre em Parâmetros, como sempre foi', () => {
    expect(subAbaInicial(ADMIN)).toBe('parametros')
  })

  it('para o operador abre na primeira que ele VÊ', () => {
    // Abrir sempre em "parametros" deixaria a tela do operador vazia — uma
    // aba selecionada que não existe na lista dele parece defeito.
    expect(subAbaInicial(OPERADOR)).toBe('cidades')
  })
})
