import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { AlertCircle, Bot, CheckCircle2, Hourglass, Loader2, X, XCircle } from 'lucide-react'
import { Aviso, Botao } from '../ui.jsx'

/**
 * Acompanha uma execução enfileirada.
 *
 * O robô leva 2-4 minutos e roda no executor, em outro processo — a tela nunca
 * espera por ele. Aqui só lemos o estado, com polling de 2s enquanto não
 * terminar. O desenho existe por uma razão: o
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

  if (erro) {
    return (
      <Aviso tom="erro" icone={AlertCircle}>
        Não consegui acompanhar a execução: {erro}
      </Aviso>
    )
  }
  if (!estado) {
    return (
      <Aviso tom="info" icone={Loader2}>Consultando a fila…</Aviso>
    )
  }

  return (
    <section className="bg-zinc-900 border border-indigo-500/30 rounded-xl p-5 space-y-3">
      <div className="flex items-center justify-between gap-3 border-b border-zinc-800/80 pb-3">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-indigo-400" aria-hidden="true" />
          <h2 className="font-semibold text-zinc-100 text-sm">
            Execução <span className="font-mono tabular-nums text-indigo-400">#{estado.id}</span>
          </h2>
        </div>
        <Botao variante="fantasma" tamanho="sm" icone={X} onClick={aoFechar}>Fechar</Botao>
      </div>

      {estado.status === 'pendente' && (
        <Aviso tom="info" icone={Hourglass}>
          {estado.posicao_na_fila > 0
            ? `Na fila — ${estado.posicao_na_fila} ${estado.posicao_na_fila === 1 ? 'execução' : 'execuções'} na frente. `
              + 'O robô abre um navegador por vez; a sua começa assim que chegar a vez.'
            : 'É a próxima — começando em instantes.'}
        </Aviso>
      )}

      {estado.status === 'executando' && (
        <>
          <Aviso tom="info" icone={Loader2}>
            <span className="font-semibold">Em andamento</span>
          </Aviso>
          {/* O passo atual vem do robô e muda a cada etapa. Monoespaçado porque
              costuma trazer número de chamado e nome de fila. */}
          <pre className="bg-zinc-950 border border-zinc-800 rounded-lg p-3 text-xs
                          text-zinc-300 font-mono whitespace-pre-wrap break-words">
            {estado.progresso || 'iniciando…'}
          </pre>
        </>
      )}

      {estado.status === 'executado' && (
        <Aviso tom="ok" icone={CheckCircle2}>
          <strong className="font-semibold">Chamados criados!</strong>
          <div className="mt-1 font-mono tabular-nums text-xs">
            Pai: {estado.chamado_pai || '?'} · Filho: {estado.chamado_filho || '?'}
          </div>
        </Aviso>
      )}

      {estado.status === 'erro' && (
        <Aviso tom="erro" icone={XCircle}>
          <strong className="font-semibold">A execução falhou.</strong>
          <div className="mt-1">{estado.erro || 'ver log'}</div>
          {estado.chamado_pai && (
            <div className="mt-3 pt-3 border-t border-rose-500/20">
              O chamado <strong className="font-mono">{estado.chamado_pai}</strong> JÁ EXISTE
              no OTRS e ficou sem o filho — está no Histórico para não se perder.
            </div>
          )}
        </Aviso>
      )}

      {estado.status === 'cancelado' && (
        <Aviso tom="info" icone={XCircle}>Execução cancelada.</Aviso>
      )}
    </section>
  )
}
