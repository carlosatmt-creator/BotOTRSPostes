import { useEffect, useState } from 'react'
import { api } from '../api.js'

/**
 * Acompanha uma execução enfileirada.
 *
 * O robô leva 2-4 minutos e roda no executor, em outro processo — a tela nunca
 * espera por ele. Aqui só lemos o estado, com polling de 2s enquanto não
 * terminar. É o mesmo desenho do painel do Streamlit, e pela mesma razão: o
 * navegador pode ser fechado que o chamado é criado do mesmo jeito.
 */
export default function PainelExecucao({ id, aoFechar }) {
  const [estado, definirEstado] = useState(null)
  const [erro, definirErro] = useState(null)

  useEffect(() => {
    let vivo = true
    let timer

    async function consultar() {
      try {
        const novo = await api.execucao(id)
        if (!vivo) return
        definirEstado(novo)
        // Para de consultar quando termina: manter o timer rodando gastaria
        // requisição para sempre numa aba esquecida aberta.
        if (!novo.terminou) timer = setTimeout(consultar, 2000)
      } catch (e) {
        if (vivo) definirErro(e.message)
      }
    }
    consultar()
    return () => { vivo = false; clearTimeout(timer) }
  }, [id])

  if (erro) return <div className="aviso erro">Não consegui acompanhar a execução: {erro}</div>
  if (!estado) return <div className="aviso info">Consultando a fila…</div>

  return (
    <div className="cartao progresso">
      <div className="item cabecalho" style={{ border: 'none', padding: 0, marginBottom: '.6rem' }}>
        <strong>Execução #{estado.id}</strong>
        <button className="secundario" onClick={aoFechar}>Fechar</button>
      </div>

      {estado.status === 'pendente' && (
        <div className="aviso info">
          {estado.posicao_na_fila > 0
            ? `⏳ Na fila — ${estado.posicao_na_fila} ${estado.posicao_na_fila === 1 ? 'execução' : 'execuções'} na frente. `
              + 'O robô abre um navegador por vez; a sua começa assim que chegar a vez.'
            : '⏳ É a próxima — começando em instantes.'}
        </div>
      )}

      {estado.status === 'executando' && (
        <>
          <div className="aviso info">🤖 Em andamento</div>
          <code>{estado.progresso || 'iniciando…'}</code>
        </>
      )}

      {estado.status === 'executado' && (
        <div className="aviso ok">
          🎉 <strong>Chamados criados!</strong><br />
          Pai: {estado.chamado_pai || '?'} · Filho: {estado.chamado_filho || '?'}
        </div>
      )}

      {estado.status === 'erro' && (
        <div className="aviso erro">
          ❌ <strong>A execução falhou.</strong><br />
          {estado.erro || 'ver log'}
          {estado.chamado_pai && (
            <><br /><br />⚠️ O chamado <strong>{estado.chamado_pai}</strong> JÁ EXISTE no OTRS e
            ficou sem o filho — está no Histórico para não se perder.</>
          )}
        </div>
      )}

      {estado.status === 'cancelado' && (
        <div className="aviso info">Execução cancelada.</div>
      )}
    </div>
  )
}
