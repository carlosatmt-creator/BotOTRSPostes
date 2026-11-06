// Camada de dados da aba Fechamento (v1.63.0), fora do componente para ter
// teste em Node puro — dentro do `.jsx` ela só se prova clicando.
//
// O que mora aqui são as decisões que, erradas, custam caro e caladas:
// quando a tela deve continuar perguntando ao servidor (senão o operador
// aprova e nada parece acontecer), e quando o botão de fechar fica travado
// (senão dois cliques viram dois pedidos — o servidor recusa o segundo, mas
// a tela não deveria nem oferecer).

export const ESTADO_FECHAMENTO = 'fechado com êxito'
export const CAUSA_RAIZ = '(PEM) Troca de Poste'

/** Selo do pedido de fechamento de um candidato, ou null se não há pedido ativo. */
export function seloDoPedido(fechamento) {
  if (!fechamento) return null
  if (fechamento.status === 'pendente') {
    return { tom: 'aviso', texto: 'Aprovado — aguardando o robô', girando: true }
  }
  if (fechamento.status === 'executando') {
    return { tom: 'info', texto: 'Fechando no OTRS…', girando: true }
  }
  return null
}

/** Situação da leitura das respostas do filho, para o botão e o texto. */
export function situacaoDasRespostas(respostas) {
  if (!respostas) return 'nunca'
  if (respostas.status === 'pendente' || respostas.status === 'lendo') return 'lendo'
  if (respostas.status === 'ok') return 'lidas'
  if (respostas.status === 'erro') return 'erro'
  return 'nunca'
}

/**
 * A tela precisa continuar perguntando? Sim enquanto houver QUALQUER coisa
 * esperando o executor: um fechamento aprovado ou uma leitura pedida.
 * Sem isto, o operador aprova e a tela fica parada no "aguardando".
 */
export function haTrabalhoEmCurso(visao) {
  if (!visao) return false
  if (visao.em_andamento) return true
  return (visao.candidatos || []).some((c) =>
    seloDoPedido(c.fechamento) !== null || situacaoDasRespostas(c.respostas) === 'lendo')
}

/** Validação do modo manual, a mesma regra do servidor (que é quem decide). */
export function erroDoManual(assunto, texto) {
  if (!(assunto || '').trim()) return 'Preencha o assunto.'
  if (!(texto || '').trim()) return 'Preencha o texto.'
  if (assunto.trim().length > 250) return 'O assunto passa de 250 caracteres.'
  if (texto.trim().length > 10000) return 'O texto passa de 10.000 caracteres.'
  return null
}

/**
 * O corpo do pedido. No automático NÃO vai texto: o servidor recusa (422),
 * porque é ele quem escreve, com a hora da aprovação.
 */
export function corpoDoPedido(chamadoPai, modo, assunto, texto) {
  if (modo === 'automatico') return { chamado_pai: chamadoPai, modo }
  return { chamado_pai: chamadoPai, modo, assunto: assunto.trim(), texto: texto.trim() }
}

/** Resultados recentes que valem aviso: os de hoje, concluídos ou com erro. */
export function resultadosDeHoje(recentes, agora = new Date()) {
  // `concluido_em` é ISO com -03:00, então a data do Brasil está nos 10
  // primeiros caracteres. "Hoje" precisa ser no mesmo fuso: em UTC, depois
  // das 21h o dia já virou e os resultados da tarde sumiriam do aviso.
  const hoje = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Sao_Paulo' }).format(agora)
  return (recentes || []).filter((r) =>
    (r.status === 'concluido' || r.status === 'erro') &&
    (r.concluido_em || '').slice(0, 10) === hoje)
}
