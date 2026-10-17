import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { continuaAcompanhando, MAX_FALHAS_SEGUIDAS } from '../agendados-dados.js'
import {
  AlertCircle, AlertTriangle, Bot, CheckCircle2, ClipboardList, Hourglass,
  Paperclip, Play, Scissors, Search, X, XCircle,
} from 'lucide-react'
import { Aviso, Botao, Girando, Progresso } from '../ui.jsx'

/**
 * Acompanha uma execução enfileirada.
 *
 * O robô leva 2-4 minutos e roda no executor, em outro processo — a tela nunca
 * espera por ele. Aqui só lemos o estado, com polling de 2s enquanto não
 * terminar. O desenho existe por uma razão: o
 * navegador pode ser fechado que o chamado é criado do mesmo jeito.
 */
// O passo atual chega do robô com um emoji na frente ("🎉 Chamado ... criado").
// Aqueles textos também vão para o LOG, onde o emoji ajuda a varrer — então em
// vez de reescrever dezenas de mensagens no backend, a tela troca o emoji pelo
// ícone equivalente na hora de exibir.
const ICONE_DO_PASSO = [
  [/^\s*(🎉|✅)/u, CheckCircle2, 'text-emerald-400'],
  [/^\s*(❌|⛔)/u, XCircle, 'text-rose-400'],
  [/^\s*(⚠️|⚠)/u, AlertTriangle, 'text-amber-400'],
  [/^\s*(✂️|✂)/u, Scissors, 'text-indigo-400'],
  [/^\s*(📎)/u, Paperclip, 'text-indigo-400'],
  [/^\s*(🔎|🔍)/u, Search, 'text-indigo-400'],
  [/^\s*(📋|📝|📌)/u, ClipboardList, 'text-indigo-400'],
  [/^\s*(🚀|▶️|▶)/u, Play, 'text-indigo-400'],
  [/^\s*(⏳|⏰)/u, Hourglass, 'text-amber-400'],
  [/^\s*(🤖)/u, Bot, 'text-indigo-400'],
]

/** Uma linha de progresso do robô, com o emoji virando ícone. */
function Passo({ texto }) {
  const achado = ICONE_DO_PASSO.find(([re]) => re.test(texto))
  const [re, Icone, cor] = achado || []
  // Tira só o emoji do começo; o resto do texto vai inteiro, inclusive
  // números de chamado, que é o que interessa ler.
  const limpo = achado ? texto.replace(re, '').trim() : texto.trim()
  return (
    <div className="flex items-start gap-2.5">
      {Icone
        ? <Icone className={`w-4 h-4 shrink-0 mt-0.5 ${cor}`} aria-hidden="true" />
        : <Girando className="w-4 h-4 shrink-0 mt-0.5 text-indigo-400" />}
      <span className="text-sm text-zinc-200 leading-relaxed break-words">{limpo}</span>
    </div>
  )
}

export default function PainelExecucao({ id, aoFechar }) {
  const [estado, definirEstado] = useState(null)
  const [erro, definirErro] = useState(null)
  // `desistiu`: as tentativas se esgotaram e o polling PAROU. Até 17/10/2026
  // a tela não sabia disso e seguia dizendo "Continuando a tentar…" com a
  // barra de "Em andamento" animada, para sempre — mentindo duas vezes.
  // `rodada` só existe para o botão "Retomar" reiniciar o efeito.
  const [desistiu, definirDesistiu] = useState(false)
  const [rodada, definirRodada] = useState(0)

  useEffect(() => {
    let vivo = true
    let timer
    let falhasSeguidas = 0

    async function consultar() {
      try {
        const novo = await api.execucao(id)
        if (!vivo) return
        falhasSeguidas = 0
        definirDesistiu(false)
        definirEstado(novo)
        // Uma consulta que deu certo apaga o erro de uma falha anterior — sem
        // isto a tela ficava presa no aviso de erro para sempre, mesmo depois
        // da rede voltar e o polling seguir normalmente.
        definirErro(null)
        // Para de consultar quando termina: manter o timer rodando gastaria
        // requisição para sempre numa aba esquecida aberta.
        if (!novo.terminou) timer = setTimeout(consultar, 2000)
      } catch (e) {
        if (!vivo) return
        falhasSeguidas += 1
        definirErro(e.message)
        // O robô roda no executor, num processo à parte — uma falha de rede
        // aqui não significa que ele parou. Desistir de primeira faria a tela
        // dizer "falhou" para sempre enquanto o chamado continua sendo criado
        // do mesmo jeito. Por isso insiste um pouco antes de desistir de vez.
        if (continuaAcompanhando(falhasSeguidas)) timer = setTimeout(consultar, 2000)
        else definirDesistiu(true)
      }
    }
    consultar()
    return () => { vivo = false; clearTimeout(timer) }
  }, [id, rodada])

  const retomar = () => { definirDesistiu(false); definirErro(null); definirRodada((n) => n + 1) }

  // Erro SEM nenhum estado conhecido ainda (a primeira consulta falhou, ou as
  // tentativas seguintes se esgotaram): não há nada além do erro para mostrar.
  if (erro && !estado) {
    return (
      <Aviso tom="erro" icone={AlertCircle}>
        Não consegui acompanhar a execução: {erro}
        {desistiu && (
          <div className="mt-2">
            <Botao variante="secundario" tamanho="sm" onClick={retomar}>Tentar de novo</Botao>
          </div>
        )}
      </Aviso>
    )
  }
  if (!estado) {
    return (
      <Aviso tom="info"><Girando /> Consultando a fila…</Aviso>
    )
  }

  return (
    <section className="bg-zinc-900 border border-indigo-500/30 rounded-xl p-5 space-y-3">
      {/* Erro COM um estado já conhecido: mantém a última tela vista (fila,
          progresso, resultado) em vez de trocá-la por um card de erro — o
          robô continua rodando no executor, então sumir com o que já se sabe
          seria uma informação a menos, não a mais. */}
      {erro && !desistiu && (
        <Aviso tom="erro" icone={AlertCircle}>
          Não consegui atualizar agora ({erro}). Continuando a tentar…
        </Aviso>
      )}
      {desistiu && (
        <Aviso tom="erro" icone={AlertCircle}>
          Perdi o contato com o servidor depois de {MAX_FALHAS_SEGUIDAS} tentativas ({erro}).
          A execução continua no servidor; o que parou foi esta tela de acompanhá-la — o
          que aparece abaixo é o último estado visto.
          <div className="mt-2">
            <Botao variante="secundario" tamanho="sm" onClick={retomar}>Retomar acompanhamento</Botao>
          </div>
        </Aviso>
      )}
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
        <div className="space-y-3">
          {/* Barra INDETERMINADA de propósito: o robô relata passos, não
              percentuais, e uma barra que anda sozinha inventaria um número
              que o sistema não sabe. Ela diz "está vivo", que é o que falta. */}
          {/* Sem a barra animada quando o acompanhamento parou: ela diria
              "está vivo" sobre algo que esta tela já não sabe. */}
          {!desistiu && <Progresso rotulo="Em andamento" />}
          <div className="bg-zinc-950 border border-zinc-800 rounded-lg p-3">
            <Passo texto={estado.progresso || 'iniciando…'} />
          </div>
        </div>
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
