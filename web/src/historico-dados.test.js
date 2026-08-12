// Testes da camada de dados do Histórico — os primeiros testes do front.
//
// Rodam em Node puro, sem navegador e sem DOM: é exatamente por isso que estas
// funções foram tiradas do componente. O que se prova aqui é o que já quebrou
// ou quase quebrou na mão — planilha que o Excel lê errado, laço de lotes que
// não termina, e a conta de página que dava NaN em "Todos".
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  LOTE_API,
  MAXIMO_DE_LOTES,
  carregarHistoricoInteiro,
  celula,
  contarChamados,
  fatiarPagina,
  filtrar,
  montarCsv,
  urlDoChamado,
} from './historico-dados.js'
import { api } from './api.js'

/** Um registro do histórico, com o mínimo que as funções olham. */
function registro(n, extras = {}) {
  return {
    data_criacao: `0${(n % 9) + 1}/08/2026 09:00:00`,
    assunto: `Troca de postes ${n} - Patos de Minas`,
    chamado_pai: `2026${String(n).padStart(9, '0')}`,
    chamado_filho: `2026${String(n + 500).padStart(9, '0')}`,
    status_pai: 'Aberto',
    status_filho: 'Aberto',
    ...extras,
  }
}

describe('planilha', () => {
  it('escapa aspas e trata vazio como célula vazia', () => {
    expect(celula('Rua "das Flores"')).toBe('"Rua ""das Flores"""')
    expect(celula(null)).toBe('""')
    expect(celula(undefined)).toBe('""')
    expect(celula(0)).toBe('"0"')
  })

  it('desarma fórmula do Excel com apóstrofo', () => {
    // O assunto é texto livre. Sem isto, `=1+1` vira conta na planilha, e
    // `=HYPERLINK(...)` vira coisa pior.
    expect(celula('=1+1')).toBe('"\'=1+1"')
    expect(celula('-4 postes')).toBe('"\'-4 postes"')
    expect(celula('+55 34 9999')).toBe('"\'+55 34 9999"')
    expect(celula('@canal')).toBe('"\'@canal"')
    expect(celula('Troca de postes')).toBe('"Troca de postes"')
  })

  it('começa com BOM e separa por ponto e vírgula', () => {
    const csv = montarCsv([registro(1)])

    expect(csv.charCodeAt(0)).toBe(0xfeff)
    const [cabecalho, primeira] = csv.slice(1).split('\r\n')
    expect(cabecalho.split(';')[0]).toBe('"Criado em"')
    expect(cabecalho.split(';')).toHaveLength(11)
    expect(primeira.split(';')).toHaveLength(11)
  })

  it('mantém acento e leva as contagens de aviso', () => {
    const csv = montarCsv([registro(1, { notificacoes: { ok: 2, falhas: 1 } })])

    expect(csv).toContain('"Situação pai"')
    expect(csv).toContain('"2";"1"')
  })

  it('sem registro, sai só o cabeçalho', () => {
    const linhas = montarCsv([]).trim().split('\r\n')
    expect(linhas).toHaveLength(1)
  })
})

describe('carga em lotes', () => {
  beforeEach(() => vi.restoreAllMocks())

  it('pede lote após lote até vir um incompleto', async () => {
    const cheio = Array.from({ length: LOTE_API }, (_, i) => registro(i))
    const resto = Array.from({ length: 13 }, (_, i) => registro(LOTE_API + i))
    const espiao = vi.spyOn(api, 'historico')
      .mockResolvedValueOnce(cheio)
      .mockResolvedValueOnce(resto)

    const { registros, truncado } = await carregarHistoricoInteiro()

    expect(espiao.mock.calls).toEqual([[LOTE_API, 0], [LOTE_API, LOTE_API]])
    expect(registros).toHaveLength(LOTE_API + 13)
    expect(truncado).toBe(false)
  })

  it('um lote incompleto de primeira encerra na hora', async () => {
    const espiao = vi.spyOn(api, 'historico').mockResolvedValue([registro(1)])

    const { registros, truncado } = await carregarHistoricoInteiro()

    expect(espiao).toHaveBeenCalledTimes(1)
    expect(registros).toHaveLength(1)
    expect(truncado).toBe(false)
  })

  it('descarta o registro repetido na fronteira dos lotes', async () => {
    // Um chamado criado no meio da leitura empurra a lista: o último do lote 1
    // reaparece como primeiro do lote 2. Sem o dedupe, a linha sai duplicada na
    // tabela e os contadores passam a mentir.
    const cheio = Array.from({ length: LOTE_API }, (_, i) => registro(i))
    const segundo = [registro(LOTE_API - 1), registro(LOTE_API)]
    vi.spyOn(api, 'historico')
      .mockResolvedValueOnce(cheio)
      .mockResolvedValueOnce(segundo)

    const { registros } = await carregarHistoricoInteiro()

    expect(registros).toHaveLength(LOTE_API + 1)
    const pais = registros.map((r) => r.chamado_pai)
    expect(new Set(pais).size).toBe(pais.length)
  })

  it('para na trava se a API ignorar o deslocamento', async () => {
    // Cenário de servidor com defeito: todo lote volta cheio. Sem a trava o
    // `for` não terminaria e a aba congelaria carregando para sempre.
    const cheio = Array.from({ length: LOTE_API }, (_, i) => registro(i))
    const espiao = vi.spyOn(api, 'historico')
      .mockImplementation(async () => cheio.map((r, i) => registro(i + Math.random())))

    const { truncado } = await carregarHistoricoInteiro()

    expect(espiao).toHaveBeenCalledTimes(MAXIMO_DE_LOTES)
    expect(truncado).toBe(true)
  })
})

describe('filtro', () => {
  const registros = [
    registro(1),                                                          // os dois abertos
    registro(2, { status_pai: 'Fechado' }),                               // um aberto
    registro(3, { status_pai: 'Fechado', status_filho: 'Fechado' }),      // totalmente fechado
  ]

  it('"abertos" mantém quem tem ao menos um chamado aberto', () => {
    const r = filtrar(registros, { filtro: 'abertos' })
    expect(r.map((x) => x.chamado_pai)).toEqual([registros[0].chamado_pai, registros[1].chamado_pai])
  })

  it('"fechados" é o complemento exato de "abertos"', () => {
    const abertos = filtrar(registros, { filtro: 'abertos' }).length
    const fechados = filtrar(registros, { filtro: 'fechados' }).length
    expect(abertos + fechados).toBe(registros.length)
  })

  it('a busca olha assunto e os dois números, sem diferenciar maiúscula', () => {
    expect(filtrar(registros, { busca: 'PATOS' })).toHaveLength(3)
    expect(filtrar(registros, { busca: registros[1].chamado_filho })).toHaveLength(1)
    expect(filtrar(registros, { busca: '   ' })).toHaveLength(3)
    expect(filtrar(registros, { busca: 'não existe' })).toHaveLength(0)
  })
})

describe('contadores', () => {
  it('conta chamados, não solicitações — por isso dá o dobro', () => {
    const registros = [registro(1), registro(2, { status_filho: 'Fechado' })]
    expect(contarChamados(registros)).toEqual({ abertos: 3, fechados: 1 })
  })

  it('chamado sem status não entra em nenhuma coluna', () => {
    // Um chamado filho que não chegou a ser criado fica nulo. Somá-lo aos
    // abertos faria a tela cobrar atenção por algo que não existe.
    const registros = [registro(1, { status_filho: null })]
    expect(contarChamados(registros)).toEqual({ abertos: 1, fechados: 0 })
  })
})

describe('paginação', () => {
  const registros = Array.from({ length: 57 }, (_, i) => registro(i))

  it('divide sem sobrepor nem pular', () => {
    const p1 = fatiarPagina(registros, 1, 25)
    const p2 = fatiarPagina(registros, 2, 25)
    const p3 = fatiarPagina(registros, 3, 25)

    expect([p1.naPagina.length, p2.naPagina.length, p3.naPagina.length]).toEqual([25, 25, 7])
    expect(p1.totalPaginas).toBe(3)
    const juntos = [...p1.naPagina, ...p2.naPagina, ...p3.naPagina]
    expect(juntos).toEqual(registros)
  })

  it('"Todos" mostra tudo numa página só, sem NaN', () => {
    // Foi aqui que a conta quebrou na mão: `(1 - 1) * Infinity` é NaN, e o
    // slice com NaN devolve lista vazia — tabela em branco com 57 carregados.
    const r = fatiarPagina(registros, 1, Infinity)

    expect(r.primeiro).toBe(0)
    expect(Number.isNaN(r.primeiro)).toBe(false)
    expect(r.naPagina).toHaveLength(57)
    expect(r.totalPaginas).toBe(1)
  })

  it('página fora da faixa cai na última válida', () => {
    // Acontece de verdade: estava na página 3 e o filtro apertou.
    const r = fatiarPagina(registros.slice(0, 10), 3, 25)
    expect(r.paginaAtual).toBe(1)
    expect(r.naPagina).toHaveLength(10)
  })

  it('lista vazia continua sendo uma página', () => {
    const r = fatiarPagina([], 1, 25)
    expect(r.totalPaginas).toBe(1)
    expect(r.naPagina).toEqual([])
  })
})

describe('urlDoChamado', () => {
  const PORNUM = 'https://otrs.exemplo/index.pl?Action=AgentTicketZoom;TicketNumber={numero}'
  const PORID = 'https://otrs.exemplo/index.pl?Action=AgentTicketZoom;TicketID={id}'

  it('prefere o TicketID quando ele é conhecido', () => {
    // O motivo de existir: abrir por número mostra o chamado certo, mas deixa
    // o assistente de IA em modo genérico, e aí não dá para fechar o chamado.
    expect(urlDoChamado('202602', '303954', PORNUM, PORID))
      .toBe('https://otrs.exemplo/index.pl?Action=AgentTicketZoom;TicketID=303954')
  })

  it('cai no número quando o ID ainda não foi colhido', () => {
    expect(urlDoChamado('202602', null, PORNUM, PORID))
      .toBe('https://otrs.exemplo/index.pl?Action=AgentTicketZoom;TicketNumber=202602')
    expect(urlDoChamado('202602', '  ', PORNUM, PORID)).toContain('TicketNumber=202602')
  })

  it('cai no número quando o modelo por ID não está configurado', () => {
    expect(urlDoChamado('202602', '303954', PORNUM, '')).toContain('TicketNumber=202602')
  })

  it('devolve null quando não dá para montar link nenhum', () => {
    // A célula vira texto simples; um href quebrado seria pior.
    expect(urlDoChamado('202602', '303954', '', '')).toBeNull()
    expect(urlDoChamado('', '303954', PORNUM, PORID)).toBeNull()
    expect(urlDoChamado(null, null, PORNUM, PORID)).toBeNull()
  })
})
