// A partição da lista de agendamentos em "em aberto" e "encerrados". Nada
// aqui desenha nada.
//
// Fora de `componentes/Agendados.jsx` porque é o que se prova sem clicar: a
// lista chega numa requisição só e é o front que a corta em duas.

// Mesmos status que o núcleo considera "em aberto" (`AG_STATUS_ABERTOS`).
// Encerrado é o complemento: executado, erro ou cancelado.
export const ABERTOS = ['pendente', 'revisao', 'executando']

/**
 * Corta a lista nas duas seções da tela.
 *
 * Uma chamada só, trazendo tudo: os abertos viram a lista de cima e os
 * encerrados a de baixo. Pedir as duas separadamente daria duas requisições
 * para um filtro que o front faz sozinho.
 *
 * Os encerrados saem do mais recente para o mais antigo: o que acabou de sair
 * interessa mais que o de duas semanas atrás. O `reverse()` é seguro porque
 * incide sobre o array novo do `filter`, não sobre a lista do estado — inverter
 * a lista original no lugar embaralharia a tabela a cada render.
 */
export function particionarAgendamentos(lista) {
  return {
    abertos: lista.filter((a) => ABERTOS.includes(a.status)),
    encerrados: lista.filter((a) => !ABERTOS.includes(a.status)).reverse(),
  }
}

/**
 * Por que este agendamento NÃO pode ser reaberto, ou `null` se pode.
 *
 * Espelha o guard do núcleo (`AG_STATUS_REABRIVEIS` + o `chamado_pai` vazio no
 * `WHERE`). A tela nunca é a autoridade — quem recusa de verdade é o `UPDATE`
 * atômico, porque entre o render e o clique o executor pode ter mexido na
 * linha. Isto existe para o operador **entender** antes de clicar, e para o
 * botão não aparecer onde levaria a um 409 garantido.
 *
 * O caso perigoso é o segundo: erro que aconteceu DEPOIS de o pai nascer no
 * OTRS deixa `chamado_pai` preenchido, e reabrir criaria um segundo chamado
 * para a mesma solicitação. Chamado duplicado não tem desfazer.
 */
/**
 * Início da mensagem que o executor grava quando o guarda de duplicata acha
 * chamado com o mesmo assunto (`ChamadoJaExiste`). Há teste no Python
 * exigindo que o executor e este arquivo usem o MESMO texto.
 */
export const PREFIXO_JA_EXISTE = 'Ja existe chamado com este assunto'

export function motivoParaNaoReabrir(ag) {
  if (ag?.status !== 'erro') return 'Só agendamento encerrado com erro pode ser reaberto.'
  if (ag.chamado_pai && ag.destino === 'flowisp') {
    // Uai Telecom (v1.67.0): o `chamado_pai` é a TAREFA no FlowISP, e o perigo
    // é o mesmo — reabrir criaria a segunda tarefa igual.
    return `A tarefa ${ag.chamado_pai} já existe no FlowISP: a falha veio depois de criá-la. `
      + 'Reabrir criaria uma segunda tarefa para a mesma solicitação — '
      + 'confira e complete a tarefa no FlowISP.'
  }
  if (ag.chamado_pai) {
    return `O chamado pai ${ag.chamado_pai} já existe no OTRS: a falha veio depois de criá-lo. `
      + 'Reabrir abriria um segundo chamado para a mesma solicitação — '
      + 'confira o pai no OTRS e, se o filho faltar, abra-o a partir dele.'
  }
  // Barrado pelo guarda de duplicata: o erro não grava `chamado_pai`, então
  // passava pela regra acima — e reabrir era um laço. A reabertura conta
  // como retentativa, o guarda roda de novo, acha o mesmo chamado e devolve
  // ao erro. Um agendamento NOVO nasce sem tentativa e não passa pelo guarda:
  // é a saída quando o encontrado é só um homônimo.
  if ((ag.ultimo_erro || '').startsWith(PREFIXO_JA_EXISTE)) {
    return 'O OTRS já tem chamado com este assunto, e reabrir esbarraria no mesmo '
      + 'guarda e voltaria ao erro. Se o chamado encontrado é desta obra, dispense; '
      + 'se é outro com assunto parecido, crie um agendamento novo.'
  }
  return null
}

/** Atalho de leitura para a tela decidir se mostra os botões. */
export const podeReabrir = (ag) => motivoParaNaoReabrir(ag) === null

/**
 * Quantas falhas SEGUIDAS o acompanhamento de uma execução aguenta antes de
 * parar de consultar. O robô roda no executor, à parte: rede caindo aqui não
 * quer dizer que ele parou, por isso insiste um pouco antes de desistir.
 */
export const MAX_FALHAS_SEGUIDAS = 5

/** Depois de `falhas` seguidas, ainda vale tentar de novo? */
export const continuaAcompanhando = (falhas) => falhas < MAX_FALHAS_SEGUIDAS

// --- datas da obra (v1.57.0) -------------------------------------------------
// `data_obra` chega como texto 'DD/MM/AAAA', que é o formato de exibição do
// núcleo. É dele que sai a urgência na tela: o prazo real é a OBRA, não a hora
// de criar o chamado.

/** 'DD/MM/AAAA' → Date à meia-noite local, ou null se ilegível. */
export function lerDataObra(texto) {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec((texto || '').trim())
  if (!m) return null
  const d = new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]))
  // `new Date(2026, 1, 31)` vira 03/03 em silêncio: confere a volta.
  return d.getDate() === Number(m[1]) && d.getMonth() === Number(m[2]) - 1 ? d : null
}

/** Dias inteiros de `hoje` até a obra (0 = hoje, negativo = passou), ou null. */
export function diasAteObra(texto, hoje = new Date()) {
  const obra = lerDataObra(texto)
  if (!obra) return null
  const zero = new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())
  return Math.round((obra - zero) / 86400000)
}

/** Obra hoje ou amanhã: é quando um chamado parado ainda dá para salvar, e só. */
export const obraPerto = (texto, hoje) => {
  const d = diasAteObra(texto, hoje)
  return d !== null && d >= 0 && d <= 1
}

/**
 * Encerrados que ainda pedem alguém: erro cuja obra não passou.
 *
 * Ficavam dentro da tabela recolhida de "encerrados", e era ali que o
 * operador precisava achar o chamado NÃO aberto. Obra ilegível NÃO entra,
 * pelo mesmo motivo do `agendamentos_com_erro()` do núcleo: sem data não há
 * prazo para afirmar, e o `/saude` já cobre a falha recente pela janela.
 */
export function precisamDeAcao(encerrados, hoje = new Date()) {
  return (encerrados || []).filter((a) => {
    const d = diasAteObra(a?.data_obra, hoje)
    return a?.status === 'erro' && d !== null && d >= 0
  })
}

const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']

/** Dia e mês curtos de um ISO ('2026-11-06T08:00…' → {dia:'06', mes:'nov'}), ou null. */
export function diaEMes(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '')
  if (!m || Number(m[2]) < 1 || Number(m[2]) > 12) return null
  return { dia: m[3], mes: MESES[Number(m[2]) - 1] }
}

// --- atualização automática e confirmação (v1.61.0) --------------------------

export const ATUALIZAR_LISTA_MS = 30_000
export const ATUALIZAR_LISTA_EXECUTANDO_MS = 10_000

/**
 * De quanto em quanto tempo a lista se atualiza sozinha.
 *
 * Antes ela só carregava na montagem e depois de uma ação: uma obra das 07:00
 * seguia "Pendente" na tela depois de executada, e o "Precisa de ação" não
 * mostrava a falha que acabara de acontecer. 30s acompanha o cabeçalho do App;
 * com algo EXECUTANDO acelera para 10s, que é quando a tela está sendo olhada.
 */
export function intervaloDeAtualizacao(lista) {
  return (lista || []).some((a) => a?.status === 'executando')
    ? ATUALIZAR_LISTA_EXECUTANDO_MS
    : ATUALIZAR_LISTA_MS
}

/** A lista nova é igual à atual? Evita re-renderizar a tela a cada sondagem. */
export function mesmaLista(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

/**
 * O texto da confirmação de Cancelar e de Dispensar.
 *
 * O clique apaga o agendamento E os anexos, sem desfazer — e "Dispensar" fica
 * ao lado de "Abrir agora" num erro que ainda tem obra por vir. A mensagem diz
 * a consequência (o chamado NÃO será aberto) e a obra, que é o prazo real.
 */
export function textoDeConfirmacao(acao, ag) {
  const quem = `#${ag?.id} — ${ag?.cidade || '?'} (obra ${ag?.data_obra || '?'})`
  if (acao === 'dispensar') {
    return `Dispensar o agendamento ${quem}?\n\nO chamado NÃO foi aberto. Ele sai da lista `
      + 'e os anexos são apagados. Só dispense se já abriu o chamado à mão ou não precisa mais.'
  }
  return `Cancelar o agendamento ${quem}?\n\nO chamado NÃO será aberto e os anexos são apagados. Isto não tem desfazer.`
}

// --- pedidos de alteração (v1.65.0) ------------------------------------------
// O usuário comum não remarca nem cancela direto: pede, e um admin aprova.
// Enquanto espera, vale o agendamento original (decisão de 10/11/2026).

/** Texto de confirmação de quem PEDE: precisa dizer que nada muda ainda. */
export function textoDePedido(acao, ag) {
  const quem = `#${ag?.id} — ${ag?.cidade || '?'} (obra ${ag?.data_obra || '?'})`
  const verbo = acao === 'dispensar' ? 'a dispensa' : 'o cancelamento'
  return `Pedir ${verbo} do agendamento ${quem}?\n\nUm administrador precisa aprovar. `
    + 'Até lá o agendamento continua valendo: se a hora chegar antes, o chamado é aberto normalmente.'
}

/** {ag_id: pedido} dos pendentes, para cada linha saber se há pedido esperando. */
export function pendentePorAgendamento(pendentes) {
  const mapa = {}
  for (const p of pendentes || []) mapa[p.ag_id] = p
  return mapa
}

const DATA_HORA = { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Sao_Paulo' }

/** "Cancelamento" ou "Remarcação para 12/11/26 08:00". */
export function descreverPedido(p) {
  if (!p) return ''
  if (p.tipo === 'cancelar') return 'Cancelamento'
  const quando = p.executar_em_novo
    ? new Date(p.executar_em_novo).toLocaleString('pt-BR', DATA_HORA) : '?'
  return `Remarcação para ${quando}`
}

export const DECISAO = {
  aprovado: { texto: 'aprovado', tom: 'ok' },
  recusado: { texto: 'recusado', tom: 'erro' },
  sem_efeito: { texto: 'sem efeito', tom: 'neutro' },
}

/** Decisões das últimas `horas`, para quem pediu saber o que aconteceu. */
export function decisoesRecentes(recentes, agora = new Date(), horas = 24) {
  const limite = agora.getTime() - horas * 3600 * 1000
  return (recentes || []).filter((p) =>
    p.decidido_em && new Date(p.decidido_em).getTime() >= limite)
}
