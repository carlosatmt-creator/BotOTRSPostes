// A partição da aba Agendados em "em aberto" e "encerrados".
//
// Roda em Node puro, sem navegador. O que se prova aqui é a lista de status
// aberta e a ordem dos encerrados: um status que caia da lista some das DUAS
// seções ou aparece na errada — um agendamento pendente na gaveta de
// encerrados é um chamado que ninguém vai criar, e ninguém vai reparar.
import { describe, expect, it } from 'vitest'

import {
  ABERTOS, MAX_FALHAS_SEGUIDAS, PREFIXO_JA_EXISTE, continuaAcompanhando, diaEMes, diasAteObra,
  lerDataObra, motivoParaNaoReabrir, obraPerto, precisamDeAcao, particionarAgendamentos, podeReabrir,
  ATUALIZAR_LISTA_EXECUTANDO_MS, ATUALIZAR_LISTA_MS, intervaloDeAtualizacao, mesmaLista, textoDeConfirmacao,
  decisoesRecentes, descreverPedido, pendentePorAgendamento, textoDePedido,
} from './agendados-dados.js'

/** Um agendamento com o mínimo que a partição olha. */
function ag(id, status) {
  return { id, status, executar_em: `2026-08-${String(id).padStart(2, '0')}T07:00:00` }
}

describe('partição', () => {
  it('põe pendente, revisão e executando em aberto', () => {
    // São os mesmos que o núcleo chama de `AG_STATUS_ABERTOS`. Eles têm em
    // comum uma coisa só, e é a que importa: o chamado ainda não existe.
    const { abertos } = particionarAgendamentos([
      ag(1, 'pendente'), ag(2, 'revisao'), ag(3, 'executando'),
    ])
    expect(abertos.map((a) => a.id)).toEqual([1, 2, 3])
  })

  it('põe executado, erro e cancelado nos encerrados', () => {
    const { encerrados } = particionarAgendamentos([
      ag(1, 'executado'), ag(2, 'erro'), ag(3, 'cancelado'),
    ])
    expect(encerrados.map((a) => a.id).sort()).toEqual([1, 2, 3])
  })

  it('as duas seções são complemento exata uma da outra', () => {
    // Nenhum agendamento pode sumir da tela nem aparecer nas duas listas. Um
    // status novo do núcleo cai nos encerrados (visível, na gaveta), nunca no
    // vão entre as duas.
    const lista = [
      ag(1, 'pendente'), ag(2, 'executado'), ag(3, 'revisao'),
      ag(4, 'erro'), ag(5, 'executando'), ag(6, 'cancelado'),
      ag(7, 'status_que_ainda_nao_existe'),
    ]
    const { abertos, encerrados } = particionarAgendamentos(lista)

    expect(abertos.length + encerrados.length).toBe(lista.length)
    const ids = [...abertos, ...encerrados].map((a) => a.id).sort((x, y) => x - y)
    expect(ids).toEqual([1, 2, 3, 4, 5, 6, 7])
  })

  it('os abertos saem na ordem em que a API mandou', () => {
    const { abertos } = particionarAgendamentos([
      ag(3, 'pendente'), ag(1, 'pendente'), ag(2, 'revisao'),
    ])
    expect(abertos.map((a) => a.id)).toEqual([3, 1, 2])
  })

  it('os encerrados saem invertidos: o que acabou de sair primeiro', () => {
    // A gaveta pode ter semanas de histórico. O que interessa é o de cima.
    const { encerrados } = particionarAgendamentos([
      ag(1, 'executado'), ag(2, 'cancelado'), ag(3, 'erro'),
    ])
    expect(encerrados.map((a) => a.id)).toEqual([3, 2, 1])
  })

  it('não inverte a lista original no lugar', () => {
    // O `reverse()` do JavaScript altera o array em que é chamado. Se ele
    // pegasse a lista do estado, a tabela de abertos embaralharia sozinha a
    // cada render — e só na tela que já tivesse um encerrado.
    const lista = [ag(1, 'executado'), ag(2, 'pendente'), ag(3, 'erro')]
    particionarAgendamentos(lista)
    expect(lista.map((a) => a.id)).toEqual([1, 2, 3])
  })

  it('lista vazia dá duas listas vazias', () => {
    expect(particionarAgendamentos([])).toEqual({ abertos: [], encerrados: [] })
  })

  it('a lista de status abertos é a que o núcleo usa', () => {
    // Guarda de regressão explícita: `executando` NÃO pode sair daqui (o
    // agendamento em voo tem de continuar visível na lista de cima) e nenhum
    // status encerrado pode entrar.
    expect([...ABERTOS].sort()).toEqual(['executando', 'pendente', 'revisao'])
  })
})

describe('reabrir agendamento que falhou', () => {
  const comErro = (extras = {}) => ({ id: 1, status: 'erro', chamado_pai: null, ...extras })

  it('erro sem chamado pai pode ser reaberto', () => {
    expect(motivoParaNaoReabrir(comErro())).toBeNull()
    expect(podeReabrir(comErro())).toBe(true)
  })

  it('erro COM chamado pai não pode, e o motivo cita o número', () => {
    // O caso perigoso: a falha veio depois de o pai nascer no OTRS, então
    // reabrir criaria um segundo chamado para a mesma solicitação.
    const motivo = motivoParaNaoReabrir(comErro({ chamado_pai: '2026100962000123' }))

    expect(motivo).toContain('2026100962000123')
    expect(podeReabrir(comErro({ chamado_pai: '2026100962000123' }))).toBe(false)
  })

  it('chamado pai vazio conta como "não criado"', () => {
    // Espelha o `OR chamado_pai = ''` do WHERE: string vazia não é chamado.
    expect(podeReabrir(comErro({ chamado_pai: '' }))).toBe(true)
  })

  it.each(['pendente', 'revisao', 'executando', 'executado', 'cancelado'])(
    'status %s não pode ser reaberto', (status) => {
      expect(podeReabrir(comErro({ status }))).toBe(false)
    })

  it('não quebra com agendamento ausente', () => {
    // A tabela de encerrados renderiza durante a recarga da lista.
    expect(podeReabrir(undefined)).toBe(false)
    expect(podeReabrir(null)).toBe(false)
  })
})

describe('reabrir o que o guarda de duplicata barrou', () => {
  const comErro = (extras = {}) => ({ id: 1, status: 'erro', chamado_pai: null, ...extras })

  it('não oferece reabrir: seria um laço de volta ao mesmo erro', () => {
    const ag = comErro({ ultimo_erro: `${PREFIXO_JA_EXISTE} no OTRS (2026101662000733). Confira antes de abrir outro.` })
    expect(podeReabrir(ag)).toBe(false)
    expect(motivoParaNaoReabrir(ag)).toMatch(/agendamento novo/)
  })

  it('erro comum continua reabrível', () => {
    expect(podeReabrir(comErro({ ultimo_erro: 'A automação falhou (ver log)' }))).toBe(true)
  })
})

describe('acompanhamento de execução', () => {
  it('insiste até o limite e então para', () => {
    expect(continuaAcompanhando(MAX_FALHAS_SEGUIDAS - 1)).toBe(true)
    expect(continuaAcompanhando(MAX_FALHAS_SEGUIDAS)).toBe(false)
  })
})

describe('datas da obra', () => {
  const hoje = new Date(2026, 10, 5, 15, 30) // 05/11/2026, à tarde

  it('conta os dias a partir da meia-noite de hoje', () => {
    expect(diasAteObra('05/11/2026', hoje)).toBe(0)
    expect(diasAteObra('06/11/2026', hoje)).toBe(1)
    expect(diasAteObra('04/11/2026', hoje)).toBe(-1)
  })

  it('data ilegível ou impossível não vira prazo', () => {
    expect(diasAteObra('', hoje)).toBeNull()
    expect(diasAteObra('2026-11-06', hoje)).toBeNull()
    expect(lerDataObra('31/02/2026')).toBeNull()
  })

  it('perto é hoje ou amanhã, e só', () => {
    expect(obraPerto('05/11/2026', hoje)).toBe(true)
    expect(obraPerto('06/11/2026', hoje)).toBe(true)
    expect(obraPerto('07/11/2026', hoje)).toBe(false)
    expect(obraPerto('04/11/2026', hoje)).toBe(false)
  })

  it('precisa de ação: erro com obra por vir, nada mais', () => {
    const lista = [
      { id: 1, status: 'erro', data_obra: '06/11/2026' },
      { id: 2, status: 'erro', data_obra: '01/11/2026' },
      { id: 3, status: 'executado', data_obra: '06/11/2026' },
      { id: 4, status: 'erro', data_obra: '' },
    ]
    expect(precisamDeAcao(lista, hoje).map((a) => a.id)).toEqual([1])
  })

  it('dia e mês curtos do carimbo ISO', () => {
    expect(diaEMes('2026-11-06T08:00:00-03:00')).toEqual({ dia: '06', mes: 'nov' })
    expect(diaEMes(null)).toBeNull()
    expect(diaEMes('lixo')).toBeNull()
  })
})

describe('atualização automática e confirmação', () => {
  it('30s normalmente, 10s com algo executando', () => {
    expect(ATUALIZAR_LISTA_EXECUTANDO_MS).toBeLessThan(ATUALIZAR_LISTA_MS)
    expect(ATUALIZAR_LISTA_MS).toBeLessThanOrEqual(30_000)
    expect(intervaloDeAtualizacao([])).toBe(ATUALIZAR_LISTA_MS)
    expect(intervaloDeAtualizacao(null)).toBe(ATUALIZAR_LISTA_MS)
    expect(intervaloDeAtualizacao([{ status: 'pendente' }])).toBe(ATUALIZAR_LISTA_MS)
    expect(intervaloDeAtualizacao([{ status: 'pendente' }, { status: 'executando' }]))
      .toBe(ATUALIZAR_LISTA_EXECUTANDO_MS)
  })

  it('lista igual não conta como mudança', () => {
    expect(mesmaLista([{ id: 1, status: 'pendente' }], [{ id: 1, status: 'pendente' }])).toBe(true)
    expect(mesmaLista([{ id: 1, status: 'pendente' }], [{ id: 1, status: 'executado' }])).toBe(false)
    expect(mesmaLista([], [{ id: 1 }])).toBe(false)
  })

  it('a confirmação diz a consequência e a obra', () => {
    const ag = { id: 208, cidade: 'Patos de Minas', data_obra: '10/11/2026' }
    const cancelar = textoDeConfirmacao('cancelar', ag)
    expect(cancelar).toMatch(/#208/)
    expect(cancelar).toMatch(/Patos de Minas/)
    expect(cancelar).toMatch(/10\/11\/2026/)
    expect(cancelar).toMatch(/NÃO será aberto/)
    expect(textoDeConfirmacao('dispensar', ag)).toMatch(/NÃO foi aberto/)
  })

  it('dispensar e cancelar não têm o mesmo texto', () => {
    const ag = { id: 1, cidade: 'X', data_obra: '01/01/2027' }
    expect(textoDeConfirmacao('dispensar', ag)).not.toBe(textoDeConfirmacao('cancelar', ag))
  })

  it('registro incompleto não quebra a mensagem', () => {
    expect(textoDeConfirmacao('cancelar', {})).toMatch(/obra \?/)
    expect(textoDeConfirmacao('cancelar', null)).toMatch(/#undefined|\?/)
  })
})

describe('pedidos de alteração (v1.65.0)', () => {
  it('a confirmação de quem pede diz que o agendamento continua valendo', () => {
    const t = textoDePedido('cancelar', { id: 7, cidade: 'Unaí', data_obra: '12/11/2026' })
    expect(t).toMatch(/administrador precisa aprovar/)
    expect(t).toMatch(/continua valendo/)
    expect(textoDePedido('dispensar', { id: 7 })).toMatch(/^Pedir a dispensa/)
  })

  it('cada agendamento acha o seu pedido pendente', () => {
    const m = pendentePorAgendamento([{ id: 1, ag_id: 7 }, { id: 2, ag_id: 9 }])
    expect(m[7].id).toBe(1)
    expect(m[8]).toBeUndefined()
  })

  it('descreve remarcação com a data no fuso do Brasil', () => {
    expect(descreverPedido({ tipo: 'cancelar' })).toBe('Cancelamento')
    expect(descreverPedido({ tipo: 'remarcar', executar_em_novo: '2026-11-12T08:00:00-03:00' }))
      .toMatch(/^Remarcação para 12\/11\/2026,? 08:00$/)
  })

  it('só as decisões das últimas 24h viram aviso', () => {
    const agora = new Date('2026-11-10T15:00:00Z')
    const recentes = [
      { id: 1, decidido_em: '2026-11-10T11:00:00-03:00' },
      { id: 2, decidido_em: '2026-11-09T11:00:00-03:00' },
      { id: 3, decidido_em: null },
    ]
    expect(decisoesRecentes(recentes, agora).map((p) => p.id)).toEqual([1])
  })
})

describe('motivoParaNaoReabrir na Uai Telecom (FlowISP)', () => {
  it('tarefa já criada: fala de TAREFA no FlowISP, não de chamado no OTRS', () => {
    const m = motivoParaNaoReabrir({ status: 'erro', destino: 'flowisp', chamado_pai: 'tarefa-1' })
    expect(m).toContain('A tarefa tarefa-1 já existe no FlowISP')
    expect(m).not.toContain('OTRS')
  })

  it('sem tarefa criada, reabrir é permitido', () => {
    expect(motivoParaNaoReabrir({ status: 'erro', destino: 'flowisp', chamado_pai: null })).toBe(null)
  })
})
