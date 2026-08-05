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
  const [novaData, definirNovaData] = useState('')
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

  const abertos = useMemo(() => lista.filter((a) => ABERTOS.includes(a.status)), [lista])
  const encerrados = useMemo(
    // Mais recentes primeiro: o que acabou de sair interessa mais que o de
    // duas semanas atrás. O `reversed()` do Streamlit faz o mesmo.
    () => lista.filter((a) => !ABERTOS.includes(a.status)).reverse(), [lista],
  )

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

            {remarcando === ag.id ? (
              <div className="acoes">
                <input type="datetime-local" value={novaData} onChange={(e) => definirNovaData(e.target.value)} />
                <button className="secundario" onClick={async () => {
                  await agir((id) => api.remarcar(id, new Date(novaData).toISOString()), ag.id)
                  definirRemarcando(null)
                }} disabled={!novaData}>Salvar</button>
                <button className="secundario" onClick={() => definirRemarcando(null)}>Cancelar edição</button>
              </div>
            ) : (
              <div className="acoes">
                {/* "Criar agora" só antecipa a hora: quem executa continua sendo
                    o executor, um robô por vez. */}
                <button className="secundario" onClick={async () => {
                  await agir(api.executarAgora, ag.id)
                  definirAcompanhando(ag.id)
                }}>▶ Criar agora</button>
                <button className="secundario" onClick={() => {
                  definirRemarcando(ag.id)
                  definirNovaData(ag.executar_em.slice(0, 16))
                }}>🗓️ Remarcar</button>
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
                  <th>Status</th><th>Pai</th><th>Filho</th><th>Erro</th>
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
