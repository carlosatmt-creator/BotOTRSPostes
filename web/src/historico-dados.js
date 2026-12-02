// A camada de DADOS da aba Histórico: carga em lotes, filtro, contagem,
// fatiamento por página, a planilha e os predicados que a tela consulta.
// Nada aqui desenha nada.
//
// Vive fora do componente por um motivo prático: é a parte que dá para provar
// com teste automatizado sem subir navegador. `Historico.jsx` fica só com a
// tela, e estas funções ganham `historico-dados.test.js`.
import { api } from './api.js'

// Quanto a API devolve por pedido. NÃO é teto de nada: a tela pede o lote
// seguinte enquanto vier lote cheio.
//
// Por que a tela carrega o histórico INTEIRO e pagina só na exibição: os
// contadores do topo e os dois filtros valem sobre tudo, não sobre a página
// visível. Paginar na carga faria "🟢 Abertos" contar só o pedaço à vista —
// dois painéis sobre o mesmo banco discordando é pior que qualquer um deles.
export const LOTE_API = 200

// Trava de laço: se a API algum dia ignorasse o `deslocamento`, todo lote
// voltaria cheio e o `for` não terminaria. 50 lotes = 10.000 solicitações.
export const MAXIMO_DE_LOTES = 50

export const OPCOES_POR_PAGINA = [25, 50, 100]

// Colunas da planilha, na ordem em que a tabela mostra.
export const COLUNAS_PLANILHA = [
  ['Criado em', (r) => r.data_criacao],
  ['Assunto', (r) => r.assunto],
  ['Chamado pai', (r) => r.chamado_pai],
  ['Situação pai', (r) => r.status_pai],
  ['Estado pai (OTRS)', (r) => r.estado_pai],
  ['Chamado filho', (r) => r.chamado_filho],
  ['Situação filho', (r) => r.status_filho],
  ['Estado filho (OTRS)', (r) => r.estado_filho],
  ['Avisos enviados', (r) => r.notificacoes?.ok ?? ''],
  ['Avisos com falha', (r) => r.notificacoes?.falhas ?? ''],
  ['Status verificado em', (r) => r.status_verificado_em],
]

/**
 * Uma célula de CSV.
 *
 * O apóstrofo à frente de `= + - @` não é frescura: o Excel trata célula que
 * começa com esses caracteres como FÓRMULA, e o assunto do chamado é texto
 * livre digitado por quem abre a solicitação. Com o apóstrofo o Excel mostra o
 * texto e não executa nada.
 */
export function celula(valor) {
  let t = valor === null || valor === undefined ? '' : String(valor)
  // Também quebra de linha e espaço ANTES do sinal: há leitor de planilha que
  // apara o começo da célula e então vê a fórmula.
  if (/^[=+\-@\t\r\n]|^\s+[=+\-@]/.test(t)) t = `'${t}`
  return `"${t.replace(/"/g, '""')}"`
}

/**
 * CSV que o Excel em português abre com um duplo clique, sem assistente:
 * separador `;` (o `,` é separador DECIMAL aqui) e BOM no começo, sem o qual
 * ele lê UTF-8 como Latin-1 e "Divinópolis" vira "DivinÃ³polis".
 */
export function montarCsv(registros) {
  const linhas = [COLUNAS_PLANILHA.map(([titulo]) => celula(titulo)).join(';')]
  for (const r of registros) {
    linhas.push(COLUNAS_PLANILHA.map(([, ler]) => celula(ler(r))).join(';'))
  }
  // O BOM vai como escape, e não como o caractere invisível: assim ele
  // sobrevive a qualquer editor ou ferramenta que "limpe" o começo do arquivo.
  return `\uFEFF${linhas.join('\r\n')}\r\n`
}

/** Lê o histórico completo, lote a lote. Devolve `{registros, truncado}`. */
export async function carregarHistoricoInteiro() {
  const registros = []
  const vistos = new Set()
  let truncado = true
  for (let lote = 0; lote < MAXIMO_DE_LOTES; lote++) {
    const pagina = await api.historico(LOTE_API, lote * LOTE_API)
    for (const r of pagina) {
      // A ordem é por id decrescente: um chamado criado no meio da leitura
      // empurra a lista e faz o registro da fronteira aparecer duas vezes.
      const chave = `${r.chamado_pai}|${r.chamado_filho}|${r.data_criacao}`
      if (vistos.has(chave)) continue
      vistos.add(chave)
      registros.push(r)
    }
    if (pagina.length < LOTE_API) { truncado = false; break }
  }
  return { registros, truncado }
}

/**
 * Aplica os dois filtros da tela: situação e texto.
 *
 * "Só com chamado aberto" olha os DOIS chamados: basta um aberto para a
 * solicitação ainda pedir atenção. "Só totalmente fechados" é o complemento
 * exato disso — se algum dos dois estiver aberto, não entra.
 *
 * A tarefa do FlowISP (Uai Telecom, v1.67.0) fica FORA de "fechados": ninguém
 * consulta o estado dela ainda, e sem estado o complemento acima a contaria
 * como fechada — justamente a que acabou de nascer.
 */
export function filtrar(registros, { busca = '', filtro = 'todos' } = {}) {
  const termo = busca.trim().toLowerCase()
  return registros.filter((r) => {
    if (filtro === 'abertos' && r.status_pai !== 'Aberto' && r.status_filho !== 'Aberto') return false
    if (filtro === 'fechados' && (r.status_pai === 'Aberto' || r.status_filho === 'Aberto')) return false
    if (filtro === 'fechados' && r.destino === 'flowisp') return false
    if (!termo) return true
    return `${r.assunto} ${r.chamado_pai} ${r.chamado_filho}`.toLowerCase().includes(termo)
  })
}

/**
 * Conta CHAMADOS, não solicitações.
 *
 * Cada solicitação gera um pai e um filho, e é por isso que abertos + fechados
 * dá o dobro das solicitações. Contar por linha daria um número menor do que o
 * banco tem — e uma tela que discorda do banco é pior que nenhuma tela.
 */
export function contarChamados(registros) {
  let abertos = 0
  let fechados = 0
  for (const r of registros) {
    for (const campo of ['status_pai', 'status_filho']) {
      if (r[campo] === 'Aberto') abertos += 1
      else if (r[campo] === 'Fechado') fechados += 1
    }
  }
  return { abertos, fechados }
}

/**
 * A conta da paginação: quantas páginas há, qual é a válida e o que exibir.
 *
 * `porPagina` aceita `Infinity` (a opção "Todos"). Repare no guarda do
 * `primeiro`: `(1 - 1) * Infinity` é **NaN**, e um NaN aqui faria o `slice`
 * devolver lista vazia — tabela em branco com 73 registros carregados.
 *
 * A página é limitada aqui, e não num efeito de React: se a lista encolher
 * enquanto se olha a última página, um efeito só corrigiria depois de um
 * quadro com a tabela vazia na tela.
 */
export function fatiarPagina(visiveis, pagina, porPagina) {
  const totalPaginas = Math.max(1, Math.ceil(visiveis.length / porPagina))
  const paginaAtual = Math.min(Math.max(1, pagina), totalPaginas)
  const primeiro = Number.isFinite(porPagina) ? (paginaAtual - 1) * porPagina : 0
  return {
    totalPaginas,
    paginaAtual,
    primeiro,
    naPagina: visiveis.slice(primeiro, primeiro + porPagina),
  }
}

/**
 * Endereço para abrir um chamado no OTRS.
 *
 * Prefere o `TicketID` quando ele é conhecido, e o motivo não é estético: o
 * OTRS **não** deriva o TicketID a partir do TicketNumber na URL, e os módulos
 * que dependem desse parâmetro — o assistente de IA, que é por onde a equipe
 * fecha chamado — abrem em modo genérico e ficam inúteis. Abrir por número
 * mostra o chamado certo e mesmo assim quebra o fechamento.
 *
 * Cai para o modelo por número sempre que faltar o ID (chamado antigo, ainda
 * não varrido) ou o modelo por ID não estiver configurado. Devolve `null`
 * quando não dá para montar link nenhum — aí a célula vira texto simples, em
 * vez de um href quebrado.
 */
export function urlDoChamado(numero, ticketId, modeloNumero, modeloId) {
  const n = (numero || '').trim()
  if (!n) return null
  const id = String(ticketId || '').trim()
  // Só http(s): o modelo vem do `.env`, editável pelo painel, e um
  // `javascript:` ali viraria código executado no clique de cada linha.
  const seguro = (url) => (/^https?:\/\//i.test(url) ? url : null)
  if (id && modeloId && modeloId.includes('{id}')) {
    // Inseguro aqui não encerra: cai para o modelo por número, que pode ser bom.
    const porId = seguro(modeloId.replace('{id}', encodeURIComponent(id)))
    if (porId) return porId
  }
  if (modeloNumero && modeloNumero.includes('{numero}')) {
    return seguro(modeloNumero.replace('{numero}', encodeURIComponent(n)))
  }
  return null
}

/**
 * A consulta de status está em andamento?
 *
 * A espera tem DUAS fases e o operador não precisa saber a diferença: o pedido
 * na fila (`pedido_pendente_em`, até ~15s) e a consulta rodando
 * (`consulta_em_andamento`, 45-63s medidos em produção). Enquanto uma delas
 * valer, o botão fica travado e a tela segue sondando.
 *
 * Considerar só a primeira foi bug real: o botão reabilitava no meio da
 * consulta, nada mudava na tela, o operador clicava de novo — e cada clique
 * custava uma sessão inteira do OTRS. Seis cliques em 25 minutos nos logs.
 *
 * É o MESMO predicado nos dois lugares da tela (o laço de sondagem e o botão);
 * eram duas expressões separadas, e separadas elas podiam divergir — bastava
 * alguém consertar uma.
 */
export function estaOcupado(status) {
  return !!status?.pedido_pendente_em || !!status?.consulta_em_andamento
}

/**
 * Como a coluna "Avisado?" deve ler o resumo de notificações daquele chamado.
 *
 *   'ausente' — não foi pedido aviso. Vira um traço, NÃO um selo: um traço não
 *               é problema, um selo vermelho é, e confundir os dois faz o
 *               operador caçar falha onde não houve envio nenhum.
 *   'falhou'  — nenhum sucesso. É o caso que virou alarme de saúde na v1.46.0:
 *               chamado criado e ninguém avisado. Vermelho, sem meio-termo.
 *   'parcial' — alguém recebeu, alguém não.
 *   'ok'      — todos receberam.
 */
export function classificarAviso(resumo) {
  if (!resumo) return 'ausente'
  if (resumo.falhas && !resumo.ok) return 'falhou'
  if (resumo.falhas) return 'parcial'
  return 'ok'
}

/**
 * "há 12 min", "há 6h", "há 3 dias" — escala grosseira, de propósito.
 *
 * Acompanha o "Status verificado no OTRS em…". A precisão não ajudaria: o que
 * o operador decide com isso é se vale pedir uma atualização, e para essa
 * decisão "há 6h" e "há 6h13" são a mesma informação.
 */
export function faz(iso) {
  const minutos = (Date.now() - new Date(iso).getTime()) / 60000
  if (minutos < 90) return `há ${Math.max(0, Math.round(minutos))} min`
  if (minutos < 2880) return `há ${Math.round(minutos / 60)}h`
  return `há ${Math.round(minutos / 1440)} dias`
}

/**
 * O aviso de que a consulta ao OTRS não conseguiu entrar, ou `null`.
 *
 * O "verificado em…" do Histórico mentia por omissão: com o login falhando, os
 * selos ficavam CONGELADOS e nada dizia por quê. Só aparece quando a falha é
 * mais nova que a última verificação — o servidor já decide isso
 * (`login_recusado_ativo`), então aqui basta olhar se veio.
 */
export function avisoDeLoginRecusado(status) {
  if (!status?.login_recusado_em) return null
  const quando = new Date(status.login_recusado_em)
  if (Number.isNaN(quando.getTime())) return null
  return {
    quando: quando.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }),
    motivo: status.login_motivo || 'login recusado, motivo não registrado.',
  }
}
