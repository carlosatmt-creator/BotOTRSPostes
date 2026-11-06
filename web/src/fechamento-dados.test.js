// A camada de dados da aba Fechamento. Roda em Node puro, sem navegador.
//
// O que se prova: a tela continua perguntando enquanto há trabalho no
// executor (senão a aprovação parece não ter acontecido), o pedido automático
// não carrega texto (o servidor o recusaria) e "hoje" é o dia do Brasil.
import { describe, expect, it } from 'vitest'
import {
  corpoDoPedido, erroDoManual, haTrabalhoEmCurso, resultadosDeHoje,
  seloDoPedido, situacaoDasRespostas,
} from './fechamento-dados.js'

describe('seloDoPedido', () => {
  it('só pedido ATIVO tem selo', () => {
    expect(seloDoPedido(null)).toBe(null)
    expect(seloDoPedido({ status: 'pendente' }).girando).toBe(true)
    expect(seloDoPedido({ status: 'executando' }).texto).toMatch(/Fechando/)
    expect(seloDoPedido({ status: 'concluido' })).toBe(null)
    expect(seloDoPedido({ status: 'erro' })).toBe(null)
  })
})

describe('situacaoDasRespostas', () => {
  it('pendente e lendo são a mesma espera para quem olha', () => {
    expect(situacaoDasRespostas(undefined)).toBe('nunca')
    expect(situacaoDasRespostas({ status: 'pendente' })).toBe('lendo')
    expect(situacaoDasRespostas({ status: 'lendo' })).toBe('lendo')
    expect(situacaoDasRespostas({ status: 'ok' })).toBe('lidas')
    expect(situacaoDasRespostas({ status: 'erro' })).toBe('erro')
  })
})

describe('haTrabalhoEmCurso', () => {
  const quieto = { em_andamento: false, candidatos: [{ fechamento: null, respostas: { status: 'ok' } }] }

  it('quieto quando nada espera o executor', () => {
    expect(haTrabalhoEmCurso(quieto)).toBe(false)
    expect(haTrabalhoEmCurso(null)).toBe(false)
  })

  it('fechamento aprovado, leitura pedida ou robô rodando: continua perguntando', () => {
    expect(haTrabalhoEmCurso({ ...quieto, em_andamento: true })).toBe(true)
    expect(haTrabalhoEmCurso({ candidatos: [{ fechamento: { status: 'pendente' } }] })).toBe(true)
    expect(haTrabalhoEmCurso({ candidatos: [{ respostas: { status: 'lendo' } }] })).toBe(true)
  })
})

describe('erroDoManual', () => {
  it('exige assunto e texto, com os tetos do servidor', () => {
    expect(erroDoManual('', 'x')).toMatch(/assunto/)
    expect(erroDoManual('a', '   ')).toMatch(/texto/)
    expect(erroDoManual('a'.repeat(251), 'x')).toMatch(/250/)
    expect(erroDoManual('Fechamento X', 'Texto')).toBe(null)
  })
})

describe('corpoDoPedido', () => {
  it('automático vai SEM texto: quem escreve é o servidor', () => {
    expect(corpoDoPedido('123', 'automatico', 'a', 'b')).toEqual({ chamado_pai: '123', modo: 'automatico' })
  })

  it('manual leva o texto do operador, aparado', () => {
    expect(corpoDoPedido('123', 'manual', ' A ', ' B ')).toEqual(
      { chamado_pai: '123', modo: 'manual', assunto: 'A', texto: 'B' })
  })
})

describe('resultadosDeHoje', () => {
  const recentes = [
    { status: 'concluido', concluido_em: '2026-11-06T12:01:00-03:00' },
    { status: 'erro', concluido_em: '2026-11-06T22:30:00-03:00' },
    { status: 'concluido', concluido_em: '2026-11-05T17:00:00-03:00' },
    { status: 'cancelado', concluido_em: '2026-11-06T11:00:00-03:00' },
  ]

  it('o dia é o do Brasil, mesmo depois das 21h (quando em UTC já virou)', () => {
    const tardeDaNoite = new Date('2026-11-07T01:30:00Z')   // 22:30 em São Paulo
    expect(resultadosDeHoje(recentes, tardeDaNoite)).toHaveLength(2)
  })

  it('cancelado não é resultado', () => {
    const meioDia = new Date('2026-11-06T15:00:00Z')
    expect(resultadosDeHoje(recentes, meioDia).map((r) => r.status)).toEqual(['concluido', 'erro'])
  })
})
