import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, senhaPainel } from '../api.js'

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

/** "há 12 min", "há 6h", "há 3 dias" — mesma escala da tela Streamlit. */
function faz(iso) {
  const minutos = (Date.now() - new Date(iso).getTime()) / 60000
  if (minutos < 90) return `há ${Math.max(0, Math.round(minutos))} min`
  if (minutos < 2880) return `há ${Math.round(minutos / 60)}h`
  return `há ${Math.round(minutos / 1440)} dias`
}

// Quanto a API devolve por pedido. NÃO é teto de nada: a tela pede o lote
// seguinte enquanto vier lote cheio.
//
// Por que a tela carrega o histórico INTEIRO e pagina só na exibição: os
// contadores do topo e os dois filtros valem sobre tudo, não sobre a página
// visível. Paginar na carga faria "🟢 Abertos" contar só o pedaço à vista —
// dois painéis sobre o mesmo banco discordando é pior que qualquer um deles.
const LOTE_API = 200
// Trava de laço: se a API algum dia ignorasse o `deslocamento`, todo lote
// voltaria cheio e o `for` não terminaria. 50 lotes = 10.000 solicitações.
const MAXIMO_DE_LOTES = 50

const OPCOES_POR_PAGINA = [25, 50, 100]

async function carregarHistoricoInteiro() {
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

  const carregar = useCallback(async () => {
    const [h, s] = await Promise.all([carregarHistoricoInteiro(), api.status()])
    definirRegistros(h.registros)
    definirTruncado(h.truncado)
    definirStatus(s)
    return s
  }, [])

  useEffect(() => {
    carregar().catch((e) => definirErro(e.message)).finally(() => definirCarregando(false))
  }, [carregar])

  // O detalhe dos envios traz número de telefone, então a rota exige a senha
  // do painel. Só busca quando o operador já entrou em Configurações nesta
  // sessão — sem isso a aba mostra apenas o resumo por chamado.
  useEffect(() => {
    if (!senhaPainel.ler()) { definirEnvios(null); return }
    api.notificacoesEnviadas(200).then(definirEnvios).catch(() => definirEnvios(null))
  }, [])

  // Enquanto há pedido em pé, consulta a cada 3s. Quando o executor atende,
  // recarrega a tabela — os status na tela mudaram. É o mesmo desenho do
  // painel do Streamlit, e pela mesma razão: sem retorno visível o operador
  // clica de novo, e cada clique custa uma sessão inteira do OTRS.
  useEffect(() => {
    if (!status?.pedido_pendente_em) {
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

  const visiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase()
    return registros.filter((r) => {
      if (filtro === 'abertos' && r.status_pai !== 'Aberto' && r.status_filho !== 'Aberto') return false
      if (filtro === 'fechados' && (r.status_pai === 'Aberto' || r.status_filho === 'Aberto')) return false
      if (!termo) return true
      return `${r.assunto} ${r.chamado_pai} ${r.chamado_filho}`.toLowerCase().includes(termo)
    })
  }, [registros, busca, filtro])

  // Filtrar ou buscar refaz a lista inteira: a página 3 do resultado anterior
  // não quer dizer nada no novo, e voltar para a primeira é o que qualquer
  // tabela faz. Trocar o tamanho da página também remexe as fronteiras.
  useEffect(() => { definirPagina(1) }, [busca, filtro, porPagina])

  const porPaginaNum = porPagina === 'todos' ? Infinity : Number(porPagina)
  const totalPaginas = Math.max(1, Math.ceil(visiveis.length / porPaginaNum))
  // Limita na renderização, não num efeito: se a lista encolher enquanto se
  // olha a última página (o executor fechou chamados e a tela recarregou), um
  // efeito só corrigiria depois de um quadro com a tabela vazia na tela.
  const paginaAtual = Math.min(pagina, totalPaginas)
  // Com "Todos" há uma página só, e `0 * Infinity` daria NaN — daí o guarda.
  const primeiro = Number.isFinite(porPaginaNum) ? (paginaAtual - 1) * porPaginaNum : 0
  const naPagina = useMemo(
    () => visiveis.slice(primeiro, primeiro + porPaginaNum),
    [visiveis, primeiro, porPaginaNum],
  )

  // Conta CHAMADOS, não solicitações: cada solicitação gera um pai e um filho,
  // e é por isso que abertos + fechados dá o dobro das solicitações. Contar por
  // linha daria um número menor e diferente do que o Streamlit mostra — dois
  // painéis sobre o mesmo banco discordando é pior que qualquer um dos dois.
  const { abertos, fechados } = useMemo(() => {
    let abertos = 0
    let fechados = 0
    for (const r of registros) {
      for (const campo of ['status_pai', 'status_filho']) {
        if (r[campo] === 'Aberto') abertos += 1
        else if (r[campo] === 'Fechado') fechados += 1
      }
    }
    return { abertos, fechados }
  }, [registros])

  // Sem `{numero}` no template, a célula vira texto simples em vez de um link
  // quebrado — é como o Streamlit trata a mesma situação.
  const modelo = status?.url_chamado || ''
  const temLink = modelo.includes('{numero}')

  const Chamado = ({ numero, situacao }) => {
    const n = (numero || '').trim()
    if (!n) return <>—</>
    const selo = situacao && (
      <span className={`selo ${situacao === 'Aberto' ? 'aberto' : 'fechado'}`}>{situacao}</span>
    )
    if (!temLink) return <>{n} {selo}</>
    return (
      <>
        <a href={modelo.replace('{numero}', encodeURIComponent(n))}
           target="_blank" rel="noreferrer">{n}</a>{' '}{selo}
      </>
    )
  }

  if (carregando) return <div className="vazio">Carregando…</div>
  if (erro && !registros.length) return <div className="aviso erro">{erro}</div>

  const pendente = status?.pedido_pendente_em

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
        <div className="dica" style={{ marginBottom: '.5rem' }}>
          Acrescenta o texto cru do estado (“fechado com êxito”, “pendente”…), que é
          configurável por instalação — Aberto/Fechado é uma leitura dele.
        </div>

        <div className="barra-status">
          <div className="dica">
            {status?.verificado_em
              ? <>Status verificado no OTRS em{' '}
                  <strong>{new Date(status.verificado_em).toLocaleString('pt-BR')}</strong>{' '}
                  ({faz(status.verificado_em)}).</>
              : <>Status ainda não verificado no OTRS.</>}
            {' '}A atualização é automática a cada {status?.intervalo_horas ?? 6}h.
          </div>
          {/* Desabilitado enquanto o pedido está em pé: é o que impede o clique
              repetido de virar consulta repetida. */}
          <button className="secundario" onClick={pedirAtualizacao} disabled={pedindo || !!pendente}>
            🔄 Atualizar agora
          </button>
        </div>

        {pendente && (
          <div className="aviso info" style={{ marginTop: '.7rem', marginBottom: 0 }}>
            ⏳ <strong>Atualização pedida às {new Date(pendente).toLocaleTimeString('pt-BR')}</strong> —
            o executor vai consultar {status.chamados_a_verificar} chamado(s). Leva cerca de um
            minuto e esta tela se atualiza sozinha.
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
                  <td className="numero"><Chamado numero={r.chamado_pai} situacao={r.status_pai} /></td>
                  <td className="numero"><Chamado numero={r.chamado_filho} situacao={r.status_filho} /></td>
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
          O detalhe dos envios de WhatsApp traz número de telefone — entre em
          <strong> Configurações</strong> para vê-lo aqui.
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
