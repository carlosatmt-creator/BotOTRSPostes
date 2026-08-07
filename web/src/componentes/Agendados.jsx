import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import PainelExecucao from './PainelExecucao.jsx'

const quando = (iso) => new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })

const ROTULO = {
  pendente: '⏳ Pendente', executando: '🤖 Executando agora', executado: '✅ Executado',
  erro: '❌ Erro', cancelado: '🚫 Cancelado', revisao: '⚠️ Pendente de revisão',
}

// Mesmos status que o núcleo considera "em aberto" (`AG_STATUS_ABERTOS`).
// Encerrado é o complemento: executado, erro ou cancelado.
const ABERTOS = ['pendente', 'revisao', 'executando']

export default function Agendados({ aoMudar }) {
  const [lista, definirLista] = useState([])
  const [carregando, definirCarregando] = useState(true)
  const [erro, definirErro] = useState(null)
  const [remarcando, definirRemarcando] = useState(null)
  // Data e hora separadas, por agendamento. Um mapa por id para o que foi
  // digitado sobreviver a uma recarga da lista sem se misturar entre itens.
  const [edicao, definirEdicao] = useState({})
  const [acompanhando, definirAcompanhando] = useState(null)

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
      const novo = { ...atual }
      for (const ag of lista) {
        const dia = ag.executar_em.slice(0, 10)
        const hora = ag.executar_em.slice(11, 16)
        if (!novo[ag.id] || novo[ag.id].origem !== ag.executar_em) {
          novo[ag.id] = { dia, hora, origem: ag.executar_em }
        }
      }
      return novo
    })
  }, [lista])

  const mudarEdicao = (id, campo, valor) =>
    definirEdicao((e) => ({ ...e, [id]: { ...e[id], [campo]: valor } }))

  const abertos = useMemo(() => lista.filter((a) => ABERTOS.includes(a.status)), [lista])
  const encerrados = useMemo(
    // Mais recentes primeiro: o que acabou de sair interessa mais que o de
    // duas semanas atrás, do mais recente para o mais antigo.
    () => lista.filter((a) => !ABERTOS.includes(a.status)).reverse(), [lista],
  )

  async function salvarNovaData(ag) {
    const { dia, hora } = edicao[ag.id] || {}
    const novo = new Date(`${dia}T${hora}`)
    // Checagem na tela, antes de chamar a API: o servidor também
    // recusa data no passado, mas dizer isso aqui é mais rápido e mais claro.
    if (novo <= new Date()) {
      definirErro('⛔ A nova data/hora precisa ser no futuro.')
      return
    }
    await agir((id) => api.remarcar(id, novo.toISOString()), ag.id)
    definirRemarcando(null)
  }

  async function agir(acao, id) {
    try {
      await acao(id)
      await carregar()
      aoMudar?.()
    } catch (e) {
      // A API responde 409 explicando (ex.: "está sendo executado agora e não
      // pode ser cancelado"). Mostrar o texto dela é melhor que traduzir.
      definirErro(e.message)
    }
  }

  if (carregando) return <div className="vazio">Carregando…</div>

  return (
    <>
      {erro && <div className="aviso erro">{erro}</div>}
      {acompanhando && (
        <PainelExecucao id={acompanhando} aoFechar={() => { definirAcompanhando(null); carregar() }} />
      )}

      {abertos.length === 0 ? (
        <div className="vazio">
          Nenhum chamado agendado. Use o Formulário e escolha “Agendar”.
        </div>
      ) : (
        abertos.map((ag) => (
          <div className="item" key={ag.id}>
            <div className="cabecalho">
              <div>
                <strong>#{ag.id} — {ag.cidade || '?'}</strong>{' '}
                <span className="selo">{ROTULO[ag.status] || ag.status}</span>
                <div className="meta">
                  Criar em {quando(ag.executar_em)} · obra em {ag.data_obra || '?'} ·{' '}
                  {ag.empresa} / {ag.regiao || '?'}
                  {ag.anexos > 0 && ` · ${ag.anexos} anexo(s)`}
                  {ag.enviar_whatsapp && ' · avisa por WhatsApp'}
                </div>
                <div className="meta" style={{ marginTop: '.2rem' }}>{ag.assunto}</div>
                {ag.ultimo_erro && <div className="meta" style={{ color: 'var(--erro)' }}>{ag.ultimo_erro}</div>}
              </div>
            </div>

            {/* A edição fica atrás de um botão: a lista costuma ter vários
                agendamentos, e campos abertos em todos viram ruído — além de
                deixar o "Cancelar" (que encerra o agendamento) ao lado de
                campos editáveis, convidando ao clique errado. */}
            {remarcando === ag.id ? (
              <>
                <div className="linha" style={{ marginTop: '.7rem' }}>
                  <div className="campo">
                    <label htmlFor={`data-${ag.id}`}>Nova data:</label>
                    <input id={`data-${ag.id}`} type="date" value={edicao[ag.id]?.dia || ''}
                           onChange={(e) => mudarEdicao(ag.id, 'dia', e.target.value)} />
                  </div>
                  <div className="campo">
                    <label htmlFor={`hora-${ag.id}`}>Nova hora:</label>
                    {/* step de 60s: sem isso o navegador esconde os minutos e
                        não dá para gravar horas como 12:29, que aparecem nas
                        notificações. */}
                    <input id={`hora-${ag.id}`} type="time" step="60" value={edicao[ag.id]?.hora || ''}
                           onChange={(e) => mudarEdicao(ag.id, 'hora', e.target.value)} />
                  </div>
                </div>
                <div className="acoes">
                  <button className="secundario" onClick={() => salvarNovaData(ag)}
                          disabled={!edicao[ag.id]?.dia || !edicao[ag.id]?.hora}>💾 Salvar</button>
                  <button className="secundario" onClick={() => {
                    definirRemarcando(null)
                    definirErro(null)
                    // Repõe os campos a partir do agendamento, aqui mesmo.
                    // Marcar para o efeito reinicializar não funcionaria: ele
                    // depende de `lista`, e descartar não muda a lista — o
                    // valor abandonado reaparecia ao reabrir a edição.
                    definirEdicao((e) => ({
                      ...e,
                      [ag.id]: {
                        dia: ag.executar_em.slice(0, 10),
                        hora: ag.executar_em.slice(11, 16),
                        origem: ag.executar_em,
                      },
                    }))
                  }}>Descartar</button>
                </div>
              </>
            ) : (
              <div className="acoes">
                {/* "Criar agora" só antecipa a hora: quem executa continua sendo
                    o executor, um robô por vez. */}
                <button className="secundario" onClick={async () => {
                  await agir(api.executarAgora, ag.id)
                  definirAcompanhando(ag.id)
                }}>▶ Criar agora</button>
                <button className="secundario"
                        onClick={() => { definirRemarcando(ag.id); definirErro(null) }}>
                  🗓️ Remarcar
                </button>
                <button className="secundario perigo"
                        onClick={() => agir(api.cancelar, ag.id)}>🚫 Cancelar</button>
              </div>
            )}
          </div>
        ))
      )}

      {encerrados.length > 0 && (
        <details className="cartao">
          <summary>📁 Agendamentos encerrados ({encerrados.length})</summary>
          <div className="rolagem" style={{ marginTop: '.8rem' }}>
            <table>
              <thead>
                <tr>
                  <th>#</th><th>Previsto para</th><th>Executado em</th><th>Cidade</th>
                  <th>Status</th><th>Pai</th><th>Filho</th><th>Erro</th><th></th>
                </tr>
              </thead>
              <tbody>
                {encerrados.map((a) => (
                  <tr key={a.id}>
                    <td className="numero">{a.id}</td>
                    <td className="numero">{quando(a.executar_em)}</td>
                    <td className="numero">{a.executado_em ? quando(a.executado_em) : '—'}</td>
                    <td>{a.cidade || '—'}</td>
                    <td>{ROTULO[a.status] || a.status}</td>
                    <td className="numero">{a.chamado_pai || '—'}</td>
                    <td className="numero">{a.chamado_filho || '—'}</td>
                    <td title={a.ultimo_erro || ''}>{(a.ultimo_erro || '').slice(0, 80) || '—'}</td>
                    <td>
                      {/* Um agendamento com erro TERMINOU — nada em voo, nada
                          para duplicar. Sem isto ele ficava travado para
                          sempre: nenhuma ação disponível na tela, contando
                          para o alerta de "chamado não aberto" até a janela
                          de 24h expirar sozinha. Dispensar (= cancelar) some
                          com ele da contagem na hora, sem esperar. */}
                      {a.status === 'erro' && (
                        <button className="secundario perigo"
                                onClick={() => agir(api.cancelar, a.id)}>🗑️ Dispensar</button>
                      )}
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
