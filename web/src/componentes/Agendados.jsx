import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import {
  motivoParaNaoReabrir, particionarAgendamentos, podeReabrir,
} from '../agendados-dados.js'
import PainelExecucao from './PainelExecucao.jsx'
import {
  AlertCircle, AlertTriangle, Ban, Bot, CalendarClock, CheckCircle2, Clock,
  FolderArchive, Play, RotateCcw, Save, Trash2, XCircle,
} from 'lucide-react'
import {
  Aviso, Botao, CABECALHO_TABELA, CAMPO, CORPO_TABELA, Cartao, LINHA_TABELA,
  Linha, NumeroChamado, Rotulo, Selo, TD, TH, Vazio,
} from '../ui.jsx'

// `iso` pode vir nulo: a API devolve null para carimbo malformado em vez de 500.
const quando = (iso) => (iso ? new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '?')

// A COR carrega a informação aqui: quem varre a lista acha o vermelho sem ler.
const ROTULO = {
  pendente:   { texto: 'Pendente',            tom: 'aviso',  icone: Clock },
  executando: { texto: 'Executando agora',    tom: 'info',   icone: Bot },
  executado:  { texto: 'Executado',           tom: 'ok',     icone: CheckCircle2 },
  erro:       { texto: 'Erro',                tom: 'erro',   icone: XCircle },
  cancelado:  { texto: 'Cancelado',           tom: 'neutro', icone: Ban },
  revisao:    { texto: 'Pendente de revisão', tom: 'aviso',  icone: AlertTriangle },
}

/** Selo do status, com o texto cru como reserva para um status novo do núcleo. */
function SeloStatus({ status }) {
  const r = ROTULO[status]
  if (!r) return <Selo>{status}</Selo>
  return <Selo tom={r.tom} icone={r.icone}>{r.texto}</Selo>
}

export default function Agendados({ aoMudar }) {
  const [lista, definirLista] = useState([])
  const [carregando, definirCarregando] = useState(true)
  const [erro, definirErro] = useState(null)
  const [remarcando, definirRemarcando] = useState(null)
  // Data e hora separadas, por agendamento. Um mapa por id para o que foi
  // digitado sobreviver a uma recarga da lista sem se misturar entre itens.
  const [edicao, definirEdicao] = useState({})
  const [acompanhando, definirAcompanhando] = useState(null)
  // Separado de `remarcando`: as duas edições usam o mesmo mapa `edicao`,
  // mas abrir uma não pode deixar a outra aberta na mesma linha.
  const [reabrindo, definirReabrindo] = useState(null)

  const carregar = useCallback(async () => {
    try {
      // Uma chamada só, trazendo tudo: os abertos viram a lista de cima e os
      // encerrados a de baixo. Pedir as duas separadamente daria duas
      // requisições para um filtro que o front faz sozinho.
      const todos = await api.agendamentos(false)
      definirLista(todos)
      definirErro(null)
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirCarregando(false)
    }
  }, [])

  useEffect(() => { carregar() }, [carregar])

  // Os campos nascem com a data/hora atual do agendamento e só são
  // reinicializados quando o valor no servidor muda — senão o que o operador
  // digitou seria desfeito a cada recarga da lista.
  useEffect(() => {
    definirEdicao((atual) => {
      // Só cria um objeto novo se ALGUMA entrada realmente mudar. Devolver
      // `{ ...atual }` incondicionalmente (mesmo sem nenhuma atribuição no
      // laço) cria uma referência nova a cada recarga da lista — e como
      // `carregar()` roda depois de toda ação (agir(), remarcar, cancelar),
      // isso re-renderizava a tela inteira mesmo quando nenhum agendamento
      // tinha campo de edição pendente para atualizar.
      let novo = atual
      for (const ag of lista) {
        const dia = (ag.executar_em || '').slice(0, 10)
        const hora = (ag.executar_em || '').slice(11, 16)
        if (!novo[ag.id] || novo[ag.id].origem !== ag.executar_em) {
          if (novo === atual) novo = { ...atual }
          novo[ag.id] = { dia, hora, origem: ag.executar_em }
        }
      }
      return novo
    })
  }, [lista])

  const mudarEdicao = (id, campo, valor) =>
    definirEdicao((e) => ({ ...e, [id]: { ...e[id], [campo]: valor } }))

  // A partição em si mora em `agendados-dados.js`, onde tem teste: quais status
  // contam como "em aberto" precisa acompanhar o núcleo, e os encerrados saem
  // do mais recente para o mais antigo.
  const { abertos, encerrados } = useMemo(() => particionarAgendamentos(lista), [lista])

  async function salvarNovaData(ag) {
    const { dia, hora } = edicao[ag.id] || {}
    const novo = new Date(`${dia}T${hora}`)
    // Checagem na tela, antes de chamar a API: o servidor também
    // recusa data no passado, mas dizer isso aqui é mais rápido e mais claro.
    if (novo <= new Date()) {
      definirErro('A nova data/hora precisa ser no futuro.')
      return
    }
    if (await agir((id) => api.remarcar(id, novo.toISOString()), ag.id)) definirRemarcando(null)
  }

  /** Reabre um agendamento que falhou: sem data = agora, com data = remarcado. */
  async function reabrir(ag, comData) {
    if (!comData) {
      // "Abrir agora" executa já: acompanha, como o "Criar agora".
      if (await agir((id) => api.reabrir(id), ag.id)) {
        definirReabrindo(null)
        definirAcompanhando(ag.id)
      }
      return
    }
    const { dia, hora } = edicao[ag.id] || {}
    const novo = new Date(`${dia}T${hora}`)
    // O seletor nasce com a hora ORIGINAL do agendamento, que quase sempre já
    // passou — é o ponto em que o operador mais provavelmente erra. A API
    // também recusa, mas dizer aqui é mais rápido e mais claro.
    if (novo <= new Date()) {
      definirErro('A data/hora precisa ser no futuro. Para executar imediatamente, use “Abrir agora”.')
      return
    }
    if (await agir((id) => api.reabrir(id, novo.toISOString()), ag.id)) definirReabrindo(null)
  }

  /** Devolve se deu certo: quem chama só fecha o formulário (ou abre o
   *  acompanhamento) no sucesso. Antes não devolvia nada, e um "Criar agora"
   *  recusado com 409 abria o painel de execução de algo que não ia rodar;
   *  um remarcar recusado fechava o formulário e perdia o que foi digitado. */
  async function agir(acao, id) {
    try {
      await acao(id)
      await carregar()
      aoMudar?.()
      return true
    } catch (e) {
      // A API responde 409 explicando (ex.: "está sendo executado agora e não
      // pode ser cancelado"). Mostrar o texto dela é melhor que traduzir.
      definirErro(e.message)
      return false
    }
  }

  if (carregando) return <Vazio>Carregando…</Vazio>

  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}
      {acompanhando && (
        <PainelExecucao id={acompanhando} aoFechar={() => { definirAcompanhando(null); carregar() }} />
      )}

      {abertos.length === 0 ? (
        <Cartao>
          <Vazio>Nenhum chamado agendado. Use o formulário e escolha “Agendar”.</Vazio>
        </Cartao>
      ) : (
        <div className="space-y-3">
          {abertos.map((ag) => (
            <div key={ag.id}
                 className="bg-zinc-900 border border-zinc-800 rounded-xl p-4 space-y-3">
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="font-bold text-zinc-100">
                      <span className="font-mono tabular-nums text-zinc-400">#{ag.id}</span>
                      {' — '}{ag.cidade || '?'}
                    </h3>
                    <SeloStatus status={ag.status} />
                  </div>
                  <p className="text-xs text-zinc-400">
                    Criar em {quando(ag.executar_em)} · obra em {ag.data_obra || '?'} ·{' '}
                    {ag.empresa} / {ag.regiao || '?'}
                    {ag.anexos > 0 && ` · ${ag.anexos} anexo(s)`}
                    {ag.enviar_whatsapp && ' · avisa por WhatsApp'}
                  </p>
                  <p className="text-xs text-zinc-500 font-mono break-words">{ag.assunto}</p>
                  {ag.ultimo_erro && (
                    <p className="text-xs text-rose-400 break-words">{ag.ultimo_erro}</p>
                  )}
                </div>

                {/* A edição fica atrás de um botão: a lista costuma ter vários
                    agendamentos, e campos abertos em todos viram ruído — além de
                    deixar o "Cancelar" (que encerra o agendamento) ao lado de
                    campos editáveis, convidando ao clique errado. */}
                {remarcando !== ag.id && (
                  <div className="flex items-center gap-2 shrink-0 flex-wrap">
                    {/* "Criar agora" só antecipa a hora: quem executa continua
                        sendo o executor, um robô por vez. */}
                    <Botao variante="primario" tamanho="sm" icone={Play}
                           onClick={async () => {
                             if (await agir(api.executarAgora, ag.id)) definirAcompanhando(ag.id)
                           }}>Criar agora</Botao>
                    <Botao variante="secundario" tamanho="sm" icone={CalendarClock}
                           onClick={() => { definirRemarcando(ag.id); definirErro(null) }}>
                      Remarcar
                    </Botao>
                    <Botao variante="perigo" tamanho="sm" icone={Ban}
                           onClick={() => agir(api.cancelar, ag.id)}>Cancelar</Botao>
                  </div>
                )}
              </div>

              {remarcando === ag.id && (
                <div className="pt-3 border-t border-zinc-800/60 space-y-3">
                  <Linha>
                    <div>
                      <Rotulo htmlFor={`data-${ag.id}`}>Nova data</Rotulo>
                      <input id={`data-${ag.id}`} type="date" className={CAMPO}
                             value={edicao[ag.id]?.dia || ''}
                             onChange={(e) => mudarEdicao(ag.id, 'dia', e.target.value)} />
                    </div>
                    <div>
                      <Rotulo htmlFor={`hora-${ag.id}`}>Nova hora</Rotulo>
                      {/* step de 60s: sem isso o navegador esconde os minutos e
                          não dá para gravar horas como 12:29, que aparecem nas
                          notificações. */}
                      <input id={`hora-${ag.id}`} type="time" step="60" className={CAMPO}
                             value={edicao[ag.id]?.hora || ''}
                             onChange={(e) => mudarEdicao(ag.id, 'hora', e.target.value)} />
                    </div>
                  </Linha>
                  <div className="flex gap-2 flex-wrap">
                    <Botao variante="primario" tamanho="sm" icone={Save}
                           onClick={() => salvarNovaData(ag)}
                           disabled={!edicao[ag.id]?.dia || !edicao[ag.id]?.hora}>Salvar</Botao>
                    <Botao variante="secundario" tamanho="sm" onClick={() => {
                      definirRemarcando(null)
                      definirErro(null)
                      // Repõe os campos a partir do agendamento, aqui mesmo.
                      // Marcar para o efeito reinicializar não funcionaria: ele
                      // depende de `lista`, e descartar não muda a lista — o
                      // valor abandonado reaparecia ao reabrir a edição.
                      definirEdicao((e) => ({
                        ...e,
                        [ag.id]: {
                          dia: (ag.executar_em || '').slice(0, 10),
                          hora: (ag.executar_em || '').slice(11, 16),
                          origem: ag.executar_em,
                        },
                      }))
                    }}>Descartar</Botao>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {encerrados.length > 0 && (
        <details className="bg-zinc-900 border border-zinc-800 rounded-xl overflow-hidden">
          <summary className="flex items-center gap-2 p-4 cursor-pointer text-sm
                              font-semibold text-zinc-100 hover:bg-zinc-800/30 transition-colors">
            <FolderArchive className="w-4 h-4 text-zinc-400" aria-hidden="true" />
            Agendamentos encerrados ({encerrados.length})
          </summary>
          <div className="overflow-x-auto border-t border-zinc-800">
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className={CABECALHO_TABELA}>
                <tr>
                  <th className={TH}>#</th><th className={TH}>Previsto para</th>
                  <th className={TH}>Executado em</th><th className={TH}>Cidade</th>
                  <th className={TH}>Status</th><th className={TH}>Pai</th>
                  <th className={TH}>Filho</th><th className={TH}>Erro</th>
                  <th className={TH}></th>
                </tr>
              </thead>
              <tbody className={CORPO_TABELA}>
                {encerrados.map((a) => (
                  <Fragment key={a.id}>
                  <tr className={LINHA_TABELA}>
                    <td className={`${TD} font-mono tabular-nums text-zinc-500`}>{a.id}</td>
                    <td className={`${TD} tabular-nums whitespace-nowrap`}>{quando(a.executar_em)}</td>
                    <td className={`${TD} tabular-nums whitespace-nowrap`}>
                      {a.executado_em ? quando(a.executado_em) : <span className="text-zinc-600">—</span>}
                    </td>
                    <td className={TD}>{a.cidade || <span className="text-zinc-600">—</span>}</td>
                    <td className={TD}><SeloStatus status={a.status} /></td>
                    <td className={TD}>
                      {a.chamado_pai
                        ? <NumeroChamado>{a.chamado_pai}</NumeroChamado>
                        : <span className="text-zinc-600">—</span>}
                    </td>
                    <td className={TD}>
                      {a.chamado_filho
                        ? <NumeroChamado>{a.chamado_filho}</NumeroChamado>
                        : <span className="text-zinc-600">—</span>}
                    </td>
                    <td className={`${TD} max-w-xs`} title={a.ultimo_erro || ''}>
                      {a.ultimo_erro
                        ? <span className="text-rose-400">{a.ultimo_erro.slice(0, 80)}</span>
                        : <span className="text-zinc-600">—</span>}
                    </td>
                    <td className={TD}>
                      {/* Um agendamento com erro TERMINOU — nada em voo, nada
                          para duplicar. Sem isto ele ficava travado para
                          sempre: nenhuma ação disponível na tela, contando
                          para o alerta de "chamado não aberto" até a janela
                          de 24h expirar sozinha. Dispensar (= cancelar) some
                          com ele da contagem na hora, sem esperar.

                          Reabrir é a outra saída, e a boa: dispensar perde a
                          intenção registrada e obriga a redigitar o formulário
                          inteiro, com os dados já no banco e os anexos já no
                          servidor. Só aparece quando NÃO há chamado pai — ali
                          reabrir criaria um segundo chamado de verdade. */}
                      {a.status === 'erro' && (
                        <div className="flex items-center gap-2 flex-wrap">
                          {podeReabrir(a) ? (
                            <>
                              <Botao variante="primario" tamanho="sm" icone={Play}
                                     onClick={() => reabrir(a, false)}>Abrir agora</Botao>
                              <Botao variante="secundario" tamanho="sm" icone={CalendarClock}
                                     onClick={() => {
                                       definirReabrindo(reabrindo === a.id ? null : a.id)
                                       definirErro(null)
                                     }}>Reagendar</Botao>
                            </>
                          ) : (
                            <span className="text-xs text-amber-400 max-w-xs"
                                  title={motivoParaNaoReabrir(a)}>
                              Não dá para reabrir
                            </span>
                          )}
                          <Botao variante="perigo" tamanho="sm" icone={Trash2}
                                 onClick={() => agir(api.cancelar, a.id)}>Dispensar</Botao>
                        </div>
                      )}
                    </td>
                  </tr>

                  {/* Linha expansível em vez de um campo na célula: a tabela
                      tem 9 colunas e um seletor de data dentro de uma delas
                      ficaria ilegível. O seletor nasce pré-preenchido com a
                      hora ORIGINAL do agendamento — que quase sempre já
                      passou. É deliberado: mostra ao operador quando ERA para
                      ter rodado, e o obriga a escolher a hora nova em vez de
                      a execução disparar sem ele perceber. */}
                  {reabrindo === a.id && (
                    <tr className="bg-zinc-950/40">
                      <td colSpan={9} className="px-4 py-3 border-t border-zinc-800/60">
                        <div className="space-y-3">
                          <p className="text-xs text-zinc-400">
                            Estava marcado para {quando(a.executar_em)}. Escolha a nova
                            data e hora — precisa ser no futuro.
                          </p>
                          <Linha>
                            <div>
                              <Rotulo htmlFor={`rdata-${a.id}`}>Nova data</Rotulo>
                              <input id={`rdata-${a.id}`} type="date" className={CAMPO}
                                     value={edicao[a.id]?.dia || ''}
                                     onChange={(e) => mudarEdicao(a.id, 'dia', e.target.value)} />
                            </div>
                            <div>
                              <Rotulo htmlFor={`rhora-${a.id}`}>Nova hora</Rotulo>
                              <input id={`rhora-${a.id}`} type="time" step="60" className={CAMPO}
                                     value={edicao[a.id]?.hora || ''}
                                     onChange={(e) => mudarEdicao(a.id, 'hora', e.target.value)} />
                            </div>
                          </Linha>
                          <div className="flex gap-2 flex-wrap">
                            <Botao variante="primario" tamanho="sm" icone={RotateCcw}
                                   onClick={() => reabrir(a, true)}
                                   disabled={!edicao[a.id]?.dia || !edicao[a.id]?.hora}>
                              Reagendar
                            </Botao>
                            <Botao variante="secundario" tamanho="sm"
                                   onClick={() => { definirReabrindo(null); definirErro(null) }}>
                              Descartar
                            </Botao>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </>
  )
}
