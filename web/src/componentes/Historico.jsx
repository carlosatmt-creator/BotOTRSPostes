import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api.js'
import {
  OPCOES_POR_PAGINA,
  carregarHistoricoInteiro,
  contarChamados,
  fatiarPagina,
  filtrar,
  montarCsv,
  urlDoChamado,
} from '../historico-dados.js'

/**
 * Coluna "Avisado?": resultado da notificação por WhatsApp daquele chamado.
 *
 * Célula vazia (—) significa que não foi pedido aviso, não que falhou — a
 * diferença importa: um traço não é problema, um ❌ é.
 */
function seloAviso(resumo) {
  if (!resumo) return '—'
  if (resumo.falhas && !resumo.ok) return `❌ falhou (${resumo.falhas})`
  if (resumo.falhas) return `⚠️ ${resumo.ok} ok, ${resumo.falhas} falhou`
  return `✅ ${resumo.ok}`
}

/** "há 12 min", "há 6h", "há 3 dias" — escala grosseira, de propósito. */
function faz(iso) {
  const minutos = (Date.now() - new Date(iso).getTime()) / 60000
  if (minutos < 90) return `há ${Math.max(0, Math.round(minutos))} min`
  if (minutos < 2880) return `há ${Math.round(minutos / 60)}h`
  return `há ${Math.round(minutos / 1440)} dias`
}

export default function Historico() {
  const [registros, definirRegistros] = useState([])
  const [status, definirStatus] = useState(null)
  const [busca, definirBusca] = useState('')
  const [filtro, definirFiltro] = useState('todos')
  const [carregando, definirCarregando] = useState(true)
  const [erro, definirErro] = useState(null)
  const [pedindo, definirPedindo] = useState(false)
  const [detalhado, definirDetalhado] = useState(false)
  const [envios, definirEnvios] = useState(null)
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
    return s
  }, [])

  useEffect(() => {
    carregar().catch((e) => definirErro(e.message)).finally(() => definirCarregando(false))
  }, [carregar])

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
    // achando que tinha acabado, com a consulta ainda em curso.
    const emEspera = !!status?.pedido_pendente_em || !!status?.consulta_em_andamento
    if (!emEspera) {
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
    link.click()
    // Sem o revoke o Blob fica preso na memória da aba até recarregar.
    URL.revokeObjectURL(url)
  }

  async function pedirAtualizacao() {
    definirErro(null); definirPedindo(true)
    try {
      const r = await api.atualizarStatus()
      if (!r.pedido) definirErro(r.mensagem)
      await carregar()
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

  // `ticketId` vem do histórico e pode faltar (chamado antigo, ainda não
  // varrido pela consulta de status). `urlDoChamado` resolve a preferência e
  // devolve null quando não dá para montar link — aí a célula vira texto
  // simples, em vez de um href quebrado.
  const Chamado = ({ numero, situacao, ticketId }) => {
    const n = (numero || '').trim()
    if (!n) return <>—</>
    const selo = situacao && (
      <span className={`selo ${situacao === 'Aberto' ? 'aberto' : 'fechado'}`}>{situacao}</span>
    )
    const href = urlDoChamado(n, ticketId, modelo, modeloId)
    if (!href) return <>{n} {selo}</>
    return (
      <>
        <a href={href} target="_blank" rel="noreferrer">{n}</a>{' '}{selo}
      </>
    )
  }

  if (carregando) return <div className="vazio">Carregando…</div>
  if (erro && !registros.length) return <div className="aviso erro">{erro}</div>

  const pendente = status?.pedido_pendente_em
  const rodando = !!status?.consulta_em_andamento
  // A espera tem DUAS fases e o operador não precisa saber a diferença: o
  // pedido na fila (até ~15s) e a consulta rodando (~1 min). Enquanto uma
  // delas valer, o botão fica travado. Considerar só a primeira era o bug:
  // o botão voltava a funcionar no meio da consulta, nada mudava na tela, e
  // o clique seguinte gastava outra sessão inteira do OTRS.
  const ocupado = !!pendente || rodando

  return (
    <>
      {erro && <div className="aviso erro">{erro}</div>}

      {/* Nunca deve acontecer: só chega aqui se a leitura bater na trava de
          lotes. Melhor dizer que a lista está cortada do que exibir contadores
          que parecem o total e não são. */}
      {truncado && (
        <div className="aviso info">
          ⚠️ A leitura parou nos {registros.length} registros mais recentes (trava de
          segurança da tela). Os contadores abaixo valem só para esses.
        </div>
      )}

      <div className="metricas">
        <div className="metrica"><span className="rotulo">🟢 Abertos</span><strong>{abertos}</strong></div>
        <div className="metrica"><span className="rotulo">🔴 Fechados</span><strong>{fechados}</strong></div>
        <div className="metrica"><span className="rotulo">📋 Solicitações</span><strong>{registros.length}</strong></div>
      </div>

      <div className="cartao">
        <div className="linha">
          <div className="campo">
            <label htmlFor="filtro">Mostrar:</label>
            <select id="filtro" value={filtro} onChange={(e) => definirFiltro(e.target.value)}>
              <option value="todos">Todos</option>
              <option value="abertos">Só com chamado aberto</option>
              <option value="fechados">Só totalmente fechados</option>
            </select>
          </div>
          <div className="campo">
            <label htmlFor="busca">Buscar:</label>
            <input id="busca" value={busca} placeholder="assunto ou número do chamado"
                   onChange={(e) => definirBusca(e.target.value)} />
          </div>
        </div>

        <label className="checkbox" style={{ marginTop: '.2rem' }}>
          <input type="checkbox" checked={detalhado}
                 onChange={(e) => definirDetalhado(e.target.checked)} />
          Mostrar estado detalhado do OTRS
        </label>

        <div className="barra-status">
          <div className="dica">
            {status?.verificado_em
              ? <>Status verificado no OTRS em{' '}
                  <strong>{new Date(status.verificado_em).toLocaleString('pt-BR')}</strong>{' '}
                  ({faz(status.verificado_em)}).</>
              : <>Status ainda não verificado no OTRS.</>}
          </div>
          <div className="acoes">
            {/* Exporta o que está FILTRADO, não a página à vista: quem filtra
                por "só abertos" e baixa espera a lista que pediu, inteira. */}
            <button className="secundario" onClick={baixarPlanilha} disabled={!visiveis.length}
                    title="Baixa as solicitações do filtro atual (todas as páginas)">
              📊 Baixar planilha
            </button>
            {/* Travado durante a espera INTEIRA — pedido na fila e consulta em
                curso. É o que impede o clique repetido de virar consulta
                repetida, cada uma custando uma sessão do OTRS. */}
            <button className="secundario" onClick={pedirAtualizacao} disabled={pedindo || ocupado}>
              {ocupado ? '⏳ Consultando…' : '🔄 Atualizar agora'}
            </button>
          </div>
        </div>

        {ocupado && (
          <div className="aviso info" style={{ marginTop: '.7rem', marginBottom: 0 }}>
            {rodando ? (
              <>⏳ <strong>Consultando o OTRS agora</strong> — {status.chamados_a_verificar} chamado(s),
                cerca de um minuto. Esta tela se atualiza sozinha quando terminar.</>
            ) : (
              <>⏳ <strong>Atualização pedida às {new Date(pendente).toLocaleTimeString('pt-BR')}</strong> —
                aguardando o executor pegar o trabalho (até 15 segundos).</>
            )}
          </div>
        )}
      </div>

      <div className="cartao rolagem">
        {visiveis.length === 0 ? (
          <div className="vazio">Nenhuma solicitação corresponde ao filtro.</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Criado em</th><th>Assunto</th><th>Pai</th><th>Filho</th><th>Avisado?</th>
                {detalhado && <><th>Estado Pai (OTRS)</th><th>Estado Filho (OTRS)</th></>}
              </tr>
            </thead>
            <tbody>
              {naPagina.map((r, i) => (
                <tr key={`${r.chamado_pai}-${primeiro + i}`}>
                  <td className="numero">{r.data_criacao}</td>
                  <td>{r.assunto}</td>
                  <td className="numero"><Chamado numero={r.chamado_pai} situacao={r.status_pai} ticketId={r.ticket_id_pai} /></td>
                  <td className="numero"><Chamado numero={r.chamado_filho} situacao={r.status_filho} ticketId={r.ticket_id_filho} /></td>
                  <td>{seloAviso(r.notificacoes)}</td>
                  {detalhado && (
                    <>
                      <td>{r.estado_pai || '—'}</td>
                      <td>{r.estado_filho || '—'}</td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {visiveis.length > 0 && (
          <div className="paginacao">
            <span className="dica">
              Exibindo {primeiro + 1}–{primeiro + naPagina.length} de {visiveis.length}
              {visiveis.length !== registros.length && ` (filtrado de ${registros.length})`}
              {' '}solicitaç{visiveis.length === 1 ? 'ão' : 'ões'}.
            </span>
            <div className="controles">
              <label htmlFor="por-pagina" className="dica">Por página:</label>
              <select id="por-pagina" value={porPagina}
                      onChange={(e) => definirPorPagina(e.target.value)}>
                {OPCOES_POR_PAGINA.map((n) => <option key={n} value={String(n)}>{n}</option>)}
                <option value="todos">Todos</option>
              </select>
              <button className="secundario" disabled={paginaAtual <= 1}
                      onClick={() => definirPagina(paginaAtual - 1)}>‹ Anterior</button>
              <span className="dica">Página {paginaAtual} de {totalPaginas}</span>
              <button className="secundario" disabled={paginaAtual >= totalPaginas}
                      onClick={() => definirPagina(paginaAtual + 1)}>Próxima ›</button>
            </div>
          </div>
        )}
      </div>

      {envios === null ? (
        <div className="dica" style={{ textAlign: 'center' }}>
          O detalhe dos envios de WhatsApp não pôde ser carregado.
        </div>
      ) : envios.length > 0 && (
        <details className="cartao">
          <summary>
            📲 Notificações de WhatsApp ({envios.length}
            {envios.filter((e) => !e.sucesso).length
              ? `, ${envios.filter((e) => !e.sucesso).length} com falha` : ''})
          </summary>
          <div className="rolagem" style={{ marginTop: '.8rem' }}>
            <table>
              <thead>
                <tr>
                  <th>Enviado em</th><th>Chamado</th><th>Cidade</th>
                  <th>Destinatário</th><th>Número</th><th>Anexo</th><th>Resultado</th>
                </tr>
              </thead>
              <tbody>
                {envios.map((e) => (
                  <tr key={e.id}>
                    <td className="numero">{e.enviado_em}</td>
                    <td className="numero">{e.chamado || '—'}</td>
                    <td>{e.cidade || '—'}</td>
                    <td>{e.destinatario || '—'}</td>
                    <td className="numero">{e.numero || '—'}</td>
                    <td>{e.com_anexo ? 'sim' : 'não'}</td>
                    <td title={e.erro || ''}>
                      {e.sucesso ? '✅ enviado' : `❌ ${(e.erro || 'falhou').slice(0, 60)}`}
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
