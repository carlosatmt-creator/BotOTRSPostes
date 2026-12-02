import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api.js'
import { DESTINO_FLOWISP, idCurto } from '../destinos.js'
import {
  OPCOES_POR_PAGINA,
  carregarHistoricoInteiro,
  classificarAviso,
  contarChamados,
  estaOcupado,
  fatiarPagina,
  faz,
  filtrar,
  montarCsv,
  urlDoChamado,
  avisoDeLoginRecusado,
} from '../historico-dados.js'
import {
  AlertCircle, AlertTriangle, Check, ChevronLeft, ChevronRight, Download,
  FileText, Filter, MessageSquare, RefreshCw, Search, X,
} from 'lucide-react'
import {
  Aviso, Botao, CABECALHO_TABELA, CAMPO, CORPO_TABELA, CaixaDeMarcar, Cartao,
  Girando, LINHA_TABELA, Linha, NumeroChamado, Progresso, Rotulo, SUPERFICIE, Selo,
  TD, TH, Vazio,
} from '../ui.jsx'

/** Cartão de contagem do topo. A bolinha colorida repete o código de cor da
 *  tabela, para "Abertos" e o selo verde de uma linha se lerem como a mesma
 *  informação. */
function Metrica({ cor, icone: Icone, rotulo, valor }) {
  return (
    <div className={`${SUPERFICIE} p-4`}>
      <div className="flex items-center gap-2 text-xs text-zinc-400 mb-1">
        {cor
          ? <span className={`w-2 h-2 rounded-full ${cor}`} aria-hidden="true" />
          : <Icone className="w-3.5 h-3.5 text-indigo-400" aria-hidden="true" />}
        {rotulo}
      </div>
      <p className="text-2xl font-bold text-zinc-100 tabular-nums">{valor}</p>
    </div>
  )
}

/**
 * Coluna "Avisado?": resultado da notificação por WhatsApp daquele chamado.
 *
 * Célula vazia (—) significa que não foi pedido aviso, não que falhou — a
 * diferença importa: um traço não é problema, um selo vermelho é.
 */
function SeloAviso({ resumo }) {
  // Quem lê o resumo é `classificarAviso`, em `historico-dados.js`, onde tem
  // teste. Aqui fica só a tradução para selo — a parte que só se prova olhando.
  const caso = classificarAviso(resumo)
  if (caso === 'ausente') return <span className="text-zinc-600">—</span>
  // Nenhum sucesso: é o caso que virou alarme de saúde na v1.46.0 — chamado
  // criado e ninguém avisado. Vermelho, sem meio-termo.
  if (caso === 'falhou') {
    return <Selo tom="erro" icone={X}>falhou ({resumo.falhas})</Selo>
  }
  if (caso === 'parcial') {
    return (
      <Selo tom="aviso" icone={AlertTriangle}>
        {resumo.ok} ok, {resumo.falhas} falhou
      </Selo>
    )
  }
  return <Selo tom="ok" icone={Check}>{resumo.ok}</Selo>
}

/**
 * Célula de número de chamado, com o selo de situação ao lado.
 *
 * Fora do componente de propósito. Definida DENTRO dele, a função era um tipo
 * novo a cada render, e o React não tem como saber que é a mesma coisa:
 * desmontava e remontava as ~200 células de chamado da página a cada tecla
 * digitada na busca e a cada sondagem de 30s.
 *
 * `ticketId` vem do histórico e pode faltar (chamado antigo, ainda não varrido
 * pela consulta de status). `urlDoChamado` resolve a preferência e devolve null
 * quando não dá para montar link — aí a célula vira texto simples, em vez de um
 * href quebrado.
 */
function Chamado({ numero, situacao, ticketId, modelo, modeloId }) {
  const n = (numero || '').trim()
  if (!n) return <>—</>
  const href = urlDoChamado(n, ticketId, modelo, modeloId)
  return (
    // Sem `flex-wrap`, de propósito: com ele, "Fechado" (mais largo que
    // "Aberto") caía para a linha de baixo quando a coluna apertava, e pai e
    // filho da mesma linha ficavam desalinhados. Quem cede espaço é o Assunto,
    // que quebra texto; em tela pequena a tabela já rola na própria caixa.
    <span className="flex items-center gap-1.5 whitespace-nowrap">
      <NumeroChamado href={href || undefined}>{n}</NumeroChamado>
      {situacao && <Selo tom={situacao === 'Aberto' ? 'ok' : 'neutro'}>{situacao}</Selo>}
    </span>
  )
}

/**
 * A tarefa do FlowISP (Uai Telecom, v1.67.0) no lugar do chamado pai.
 *
 * O id é um UUID de 36 caracteres; a célula mostra os 8 primeiros e o id
 * inteiro no `title`. O link leva à lista de tarefas do FlowISP — o endereço
 * de UMA tarefa ainda não foi confirmado, e um link que abre página de erro
 * é pior que um que abre a lista.
 */
function Tarefa({ id, urlTarefas }) {
  const n = (id || '').trim()
  if (!n) return <>—</>
  return (
    <span className="flex items-center gap-1.5 whitespace-nowrap" title={n}>
      <NumeroChamado href={urlTarefas || undefined}>{idCurto(n)}</NumeroChamado>
      <Selo tom="info">FlowISP</Selo>
    </span>
  )
}

export default function Historico() {
  const [registros, definirRegistros] = useState([])
  const [urlTarefas, definirUrlTarefas] = useState('')
  const [status, definirStatus] = useState(null)
  const [busca, definirBusca] = useState('')
  const [filtro, definirFiltro] = useState('todos')
  const [carregando, definirCarregando] = useState(true)
  const [erro, definirErro] = useState(null)
  const [pedindo, definirPedindo] = useState(false)
  const [detalhado, definirDetalhado] = useState(false)
  // `undefined` = ainda buscando; `null` = a busca falhou. Sem a distinção, a
  // tela abria já dizendo "não pôde ser carregado" para todo mundo, e só
  // desmentia a si mesma quando a resposta chegava.
  const [envios, definirEnvios] = useState(undefined)
  const [truncado, definirTruncado] = useState(false)
  const [porPagina, definirPorPagina] = useState('25')
  const [pagina, definirPagina] = useState(1)
  const tinhaPedido = useRef(false)
  const ultimoVerificado = useRef(null)

  const carregar = useCallback(async () => {
    const [h, s] = await Promise.all([carregarHistoricoInteiro(), api.status()])
    definirRegistros(h.registros)
    definirTruncado(h.truncado)
    definirStatus(s)
    ultimoVerificado.current = s.verificado_em
    // Uma leitura que deu certo desmente o erro anterior. Sem isto, a falha da
    // primeira carga (uma queda de rede de dois segundos) ficava no topo da
    // tela para sempre: as recargas de fundo repovoam a tabela em silêncio e
    // ninguém limpava o aviso, que passava a acusar um problema já resolvido.
    definirErro(null)
    return s
  }, [])

  useEffect(() => {
    carregar().catch((e) => definirErro(e.message)).finally(() => definirCarregando(false))
  }, [carregar])

  // Só para o link das tarefas do FlowISP; se falhar, a célula fica sem link.
  useEffect(() => {
    api.destinos().then((d) => definirUrlTarefas(d?.url_tarefas_flowisp || '')).catch(() => {})
  }, [])

  // O detalhe dos envios traz número de telefone. Até a v1.42.0 a tela só o
  // buscava depois que o operador digitava a senha do painel em Configurações;
  // agora quem entrou já está autenticado, e o próprio servidor recusa a rota
  // para quem não deveria vê-la. Falha continua virando `null`, que a tela
  // trata como "não disponível" em vez de quebrar.
  useEffect(() => {
    api.notificacoesEnviadas(200).then(definirEnvios).catch(() => definirEnvios(null))
  }, [])

  // Enquanto há pedido em pé, consulta a cada 3s. Quando o executor atende,
  // recarrega a tabela — os status na tela mudaram. É o mesmo desenho do
  // painel de execução, e pela mesma razão: sem retorno visível o operador
  // clica de novo, e cada clique custa uma sessão inteira do OTRS.
  useEffect(() => {
    // Vale para as duas fases da espera (pedido na fila e consulta rodando):
    // parar de consultar na virada de uma para a outra deixava a tela parada
    // achando que tinha acabado, com a consulta ainda em curso. É o MESMO
    // predicado que trava o botão, e agora literalmente o mesmo.
    if (!estaOcupado(status)) {
      if (tinhaPedido.current) {
        tinhaPedido.current = false
        carregar().catch(() => {})
      }
      return
    }
    tinhaPedido.current = true
    const t = setTimeout(() => { carregar().catch(() => {}) }, 3000)
    return () => clearTimeout(t)
  }, [status, carregar])

  // O executor consulta sozinho nos horários comerciais, e sem isto a tela não
  // percebia: `verificado_em` congelava na carga da aba enquanto o "(há N min)"
  // seguia contando a cada render do cabeçalho. O relógio andava e o dado não,
  // que é pior do que não mostrar nada — passa por informação viva. Aconteceu
  // de verdade: a consulta automática das 10h rodou, e a tela seguiu exibindo
  // a das 09:59.
  useEffect(() => {
    const t = setInterval(async () => {
      try {
        const s = await api.status()
        definirStatus(s)
        // A tabela inteira só é recarregada quando o status REALMENTE mudou:
        // `/status` é uma requisição pequena, `carregar()` traz o histórico
        // completo em lotes. Sondar o barato e agir só quando muda.
        if (s.verificado_em && s.verificado_em !== ultimoVerificado.current) {
          await carregar()
        }
      } catch { /* atualização de fundo: falhar aqui não vira erro na tela */ }
    }, 30000)
    return () => clearInterval(t)
  }, [carregar])

  function baixarPlanilha() {
    const url = URL.createObjectURL(
      new Blob([montarCsv(visiveis)], { type: 'text/csv;charset=utf-8' }),
    )
    const carimbo = new Date().toISOString().slice(0, 10)
    const link = document.createElement('a')
    link.href = url
    link.download = `historico-chamados-${carimbo}.csv`
    // Preso ao documento antes do clique: âncora solta não dispara download no
    // Firefox, e o botão não fazia nada por lá.
    link.style.display = 'none'
    document.body.appendChild(link)
    link.click()
    link.remove()
    // Sem o revoke o Blob fica preso na memória da aba até recarregar — mas
    // revogar na MESMA volta do laço de eventos cancela o download que acabou
    // de começar em parte dos navegadores. Um tique depois já é seguro.
    setTimeout(() => URL.revokeObjectURL(url), 0)
  }

  async function pedirAtualizacao() {
    definirErro(null); definirPedindo(true)
    try {
      const r = await api.atualizarStatus()
      // A recarga vem ANTES de anunciar a recusa: `carregar()` limpa o erro em
      // caso de sucesso, e na ordem inversa apagaria a mensagem que explica por
      // que o pedido não foi aceito.
      await carregar()
      if (!r.pedido) definirErro(r.mensagem)
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirPedindo(false)
    }
  }

  const visiveis = useMemo(
    () => filtrar(registros, { busca, filtro }),
    [registros, busca, filtro],
  )

  // Filtrar ou buscar refaz a lista inteira: a página 3 do resultado anterior
  // não quer dizer nada no novo, e voltar para a primeira é o que qualquer
  // tabela faz. Trocar o tamanho da página também remexe as fronteiras.
  useEffect(() => { definirPagina(1) }, [busca, filtro, porPagina])

  const porPaginaNum = porPagina === 'todos' ? Infinity : Number(porPagina)
  const { totalPaginas, paginaAtual, primeiro, naPagina } = useMemo(
    () => fatiarPagina(visiveis, pagina, porPaginaNum),
    [visiveis, pagina, porPaginaNum],
  )

  const { abertos, fechados } = useMemo(() => contarChamados(registros), [registros])

  const modelo = status?.url_chamado || ''
  const modeloId = status?.url_chamado_id || ''

  if (carregando) return <Vazio>Carregando…</Vazio>
  if (erro && !registros.length) return <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>

  const pendente = status?.pedido_pendente_em
  const rodando = !!status?.consulta_em_andamento
  // A espera tem DUAS fases e o operador não precisa saber a diferença: o
  // pedido na fila (até ~15s) e a consulta rodando (~1 min). Enquanto uma
  // delas valer, o botão fica travado. Considerar só a primeira era o bug:
  // o botão voltava a funcionar no meio da consulta, nada mudava na tela, e
  // o clique seguinte gastava outra sessão inteira do OTRS. Ver `estaOcupado`
  // em `historico-dados.js`, onde tem teste.
  const ocupado = estaOcupado(status)
  const avisoLogin = avisoDeLoginRecusado(status)
  const progresso = status?.consulta_progresso || null

  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}

      {/* Nunca deve acontecer: só chega aqui se a leitura bater na trava de
          lotes. Melhor dizer que a lista está cortada do que exibir contadores
          que parecem o total e não são. */}
      {truncado && (
        <Aviso tom="info" icone={AlertTriangle}>
          A leitura parou nos {registros.length} registros mais recentes (trava de
          segurança da tela). Os contadores abaixo valem só para esses.
        </Aviso>
      )}

      <section aria-labelledby="titulo-contadores">
        <h2 id="titulo-contadores" className="sr-only">Contadores de chamados</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <Metrica cor="bg-emerald-500" rotulo="Abertos" valor={abertos} />
          <Metrica cor="bg-rose-500" rotulo="Fechados" valor={fechados} />
          <Metrica icone={FileText} rotulo="Solicitações" valor={registros.length} />
        </div>
      </section>

      <Cartao icone={Filter} titulo="Filtros e atualização" className="space-y-4">
        <Linha>
          <div>
            <Rotulo htmlFor="filtro">Mostrar</Rotulo>
            <select id="filtro" className={CAMPO} value={filtro}
                    onChange={(e) => definirFiltro(e.target.value)}>
              <option value="todos">Todos</option>
              <option value="abertos">Só com chamado aberto</option>
              <option value="fechados">Só totalmente fechados</option>
            </select>
          </div>
          <div>
            <Rotulo htmlFor="busca">Buscar</Rotulo>
            <div className="relative">
              <Search className="w-4 h-4 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2
                                 pointer-events-none" aria-hidden="true" />
              <input id="busca" className={`${CAMPO} pl-9`} value={busca}
                     placeholder="assunto ou número do chamado"
                     onChange={(e) => definirBusca(e.target.value)} />
            </div>
          </div>
        </Linha>

        <CaixaDeMarcar id="detalhado" checked={detalhado}
                       onChange={(e) => definirDetalhado(e.target.checked)}>
          Mostrar estado detalhado do OTRS
        </CaixaDeMarcar>

        {/* Sem isto o "verificado em…" logo abaixo mentia por omissão: com o
            login falhando, os selos da tabela ficavam congelados e nada dizia
            por quê. O motivo vem do robô (certificado, senha, OTRS fora…). */}
        {avisoLogin && (
          <Aviso tom="erro" icone={AlertTriangle}>
            A última consulta ao OTRS não conseguiu entrar ({avisoLogin.quando}):{' '}
            {avisoLogin.motivo} Os estados abaixo estão congelados até a próxima
            consulta que der certo.
          </Aviso>
        )}

        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3
                        pt-4 border-t border-zinc-800/60">
          <p className="text-xs text-zinc-400">
            {status?.verificado_em
              ? <>Status verificado no OTRS em{' '}
                  <strong className="text-zinc-300">
                    {new Date(status.verificado_em).toLocaleString('pt-BR')}
                  </strong>{' '}({faz(status.verificado_em)}).</>
              : <>Status ainda não verificado no OTRS.</>}
          </p>
          <div className="flex items-center gap-2 shrink-0">
            {/* Exporta o que está FILTRADO, não a página à vista: quem filtra
                por "só abertos" e baixa espera a lista que pediu, inteira. */}
            <Botao variante="secundario" tamanho="sm" icone={Download}
                   onClick={baixarPlanilha} disabled={!visiveis.length}
                   title="Baixa as solicitações do filtro atual (todas as páginas)">
              Baixar planilha
            </Botao>
            {/* Travado durante a espera INTEIRA — pedido na fila e consulta em
                curso. É o que impede o clique repetido de virar consulta
                repetida, cada uma custando uma sessão do OTRS. */}
            <Botao variante="primario" tamanho="sm"
                   icone={ocupado ? undefined : RefreshCw}
                   onClick={pedirAtualizacao} disabled={pedindo || ocupado}>
              {ocupado && <Girando className="w-3.5 h-3.5" />}
              {ocupado ? 'Consultando…' : 'Atualizar agora'}
            </Botao>
          </div>
        </div>

        {ocupado && (
          <Aviso tom="info">
            <div className="space-y-2.5">
              <div className="flex items-start gap-2.5">
                <Girando className="w-4 h-4 shrink-0 mt-0.5" />
                <div className="min-w-0">
                  {rodando ? (
                    <><strong className="font-semibold">Consultando o OTRS agora</strong>
                      {' '}— cerca de um minuto. Esta tela se atualiza sozinha
                      quando terminar.</>
                  ) : (
                    <><strong className="font-semibold">
                        Atualização pedida às {new Date(pendente).toLocaleTimeString('pt-BR')}
                      </strong> — aguardando o executor pegar o trabalho (até 15 segundos).</>
                  )}
                </div>
              </div>
              {/* Determinada quando o executor já começou e informa a contagem;
                  indeterminada enquanto o pedido só está na fila, porque aí
                  ninguém sabe quantos serão lidos. */}
              <Progresso valor={progresso?.lidos ?? null}
                         total={progresso?.total ?? null}
                         rotulo={rodando ? 'Chamados verificados' : null} />
            </div>
          </Aviso>
        )}
      </Cartao>

      <section aria-labelledby="titulo-tabela"
               className={`${SUPERFICIE} overflow-hidden`}>
        <h2 id="titulo-tabela" className="sr-only">Solicitações registradas</h2>
        {/* `aria-live` porque filtrar e buscar trocam a tabela sem recarregar a
            página: sem isto a lista muda em silêncio e quem não vê a tela não
            sabe se sobrou alguma coisa. `polite` para não interromper. */}
        <p className="sr-only" aria-live="polite">
          {visiveis.length === 0
            ? 'Nenhuma solicitação corresponde ao filtro.'
            : `${visiveis.length} solicitação(ões) no filtro atual.`}
        </p>
        {visiveis.length === 0 ? (
          <Vazio>Nenhuma solicitação corresponde ao filtro.</Vazio>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className={CABECALHO_TABELA}>
                <tr>
                  <th className={TH}>Criado em</th><th className={TH}>Assunto</th>
                  <th className={TH}>Pai</th><th className={TH}>Filho</th>
                  <th className={TH}>Avisado?</th>
                  {detalhado && (
                    <><th className={TH}>Estado Pai (OTRS)</th>
                      <th className={TH}>Estado Filho (OTRS)</th></>
                  )}
                </tr>
              </thead>
              <tbody className={CORPO_TABELA}>
                {naPagina.map((r, i) => (
                  <tr key={`${r.chamado_pai}-${primeiro + i}`} className={LINHA_TABELA}>
                    <td className={`${TD} tabular-nums whitespace-nowrap text-zinc-400`}>
                      {r.data_criacao}
                    </td>
                    <td className={`${TD} font-medium text-zinc-100`}>{r.assunto}</td>
                    <td className={TD}>
                      {r.destino === DESTINO_FLOWISP
                        ? <Tarefa id={r.chamado_pai} urlTarefas={urlTarefas} />
                        : <Chamado numero={r.chamado_pai} situacao={r.status_pai}
                                   ticketId={r.ticket_id_pai}
                                   modelo={modelo} modeloId={modeloId} />}
                    </td>
                    <td className={TD}>
                      <Chamado numero={r.chamado_filho} situacao={r.status_filho}
                               ticketId={r.ticket_id_filho}
                               modelo={modelo} modeloId={modeloId} />
                    </td>
                    <td className={TD}><SeloAviso resumo={r.notificacoes} /></td>
                    {detalhado && (
                      <>
                        <td className={TD}>{r.estado_pai || <span className="text-zinc-600">—</span>}</td>
                        <td className={TD}>{r.estado_filho || <span className="text-zinc-600">—</span>}</td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {visiveis.length > 0 && (
          <div className="flex flex-col sm:flex-row items-center justify-between gap-3
                          p-3 border-t border-zinc-800 text-xs text-zinc-400">
            <span>
              Exibindo{' '}
              <span className="tabular-nums text-zinc-300">
                {primeiro + 1}–{primeiro + naPagina.length}
              </span>{' '}
              de <span className="tabular-nums text-zinc-300">{visiveis.length}</span>
              {visiveis.length !== registros.length && ` (filtrado de ${registros.length})`}
              {' '}solicitaç{visiveis.length === 1 ? 'ão' : 'ões'}.
            </span>
            <div className="flex items-center gap-2">
              <label htmlFor="por-pagina" className="shrink-0">Por página:</label>
              <select id="por-pagina" value={porPagina}
                      onChange={(e) => definirPorPagina(e.target.value)}
                      className="bg-zinc-950 border border-zinc-700/80 rounded-lg px-2 py-1.5
                                 text-xs text-zinc-200 focus:outline-none
                                 focus:ring-2 focus:ring-indigo-500/50">
                {OPCOES_POR_PAGINA.map((n) => <option key={n} value={String(n)}>{n}</option>)}
                <option value="todos">Todos</option>
              </select>
              <Botao variante="secundario" tamanho="sm" icone={ChevronLeft}
                     disabled={paginaAtual <= 1}
                     onClick={() => definirPagina(paginaAtual - 1)}>Anterior</Botao>
              <span className="whitespace-nowrap tabular-nums">
                Página {paginaAtual} de {totalPaginas}
              </span>
              <Botao variante="secundario" tamanho="sm"
                     disabled={paginaAtual >= totalPaginas}
                     onClick={() => definirPagina(paginaAtual + 1)}>
                Próxima <ChevronRight className="w-3.5 h-3.5" aria-hidden="true" />
              </Botao>
            </div>
          </div>
        )}
      </section>

      {envios === null && (
        <p className="text-center text-xs text-zinc-500">
          O detalhe dos envios de WhatsApp não pôde ser carregado.
        </p>
      )}
      {envios?.length > 0 && (
        <details className={`${SUPERFICIE} overflow-hidden`}>
          <summary className="flex items-center gap-2 p-4 cursor-pointer text-sm
                              font-semibold text-zinc-100 hover:bg-zinc-800/30 transition-colors">
            <MessageSquare className="w-4 h-4 text-zinc-400" aria-hidden="true" />
            Notificações de WhatsApp ({envios.length}
            {envios.filter((e) => !e.sucesso).length
              ? `, ${envios.filter((e) => !e.sucesso).length} com falha` : ''})
          </summary>
          <div className="overflow-x-auto border-t border-zinc-800">
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className={CABECALHO_TABELA}>
                <tr>
                  <th className={TH}>Enviado em</th><th className={TH}>Chamado</th>
                  <th className={TH}>Cidade</th><th className={TH}>Destinatário</th>
                  <th className={TH}>Número</th><th className={TH}>Anexo</th>
                  <th className={TH}>Resultado</th>
                </tr>
              </thead>
              <tbody className={CORPO_TABELA}>
                {envios.map((e) => (
                  <tr key={e.id} className={LINHA_TABELA}>
                    <td className={`${TD} tabular-nums whitespace-nowrap`}>{e.enviado_em}</td>
                    <td className={TD}>
                      {e.chamado
                        ? <NumeroChamado>{e.chamado}</NumeroChamado>
                        : <span className="text-zinc-600">—</span>}
                    </td>
                    <td className={TD}>{e.cidade || <span className="text-zinc-600">—</span>}</td>
                    <td className={TD}>{e.destinatario || <span className="text-zinc-600">—</span>}</td>
                    <td className={`${TD} font-mono tabular-nums`}>
                      {e.numero || <span className="text-zinc-600">—</span>}
                    </td>
                    <td className={TD}>{e.com_anexo ? 'sim' : 'não'}</td>
                    <td className={TD} title={e.erro || ''}>
                      {e.sucesso
                        ? <Selo tom="ok" icone={Check}>enviado</Selo>
                        : <span className="text-rose-400">{(e.erro || 'falhou').slice(0, 60)}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </>
  )
}
