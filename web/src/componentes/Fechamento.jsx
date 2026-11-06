import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { urlDoChamado } from '../historico-dados.js'
import {
  CAUSA_RAIZ, ESTADO_FECHAMENTO, corpoDoPedido, erroDoManual, haTrabalhoEmCurso,
  resultadosParaAvisar, seloDoPedido, situacaoDasRespostas,
} from '../fechamento-dados.js'
import {
  AlertCircle, CheckCircle2, ChevronDown, ChevronUp, ClipboardCheck, MessageSquare,
  RefreshCw, Send, X,
} from 'lucide-react'
import {
  Aviso, Botao, CAMPO, Cartao, DICA, Girando, NumeroChamado, Rotulo, SUPERFICIE, Selo, Vazio,
} from '../ui.jsx'

// Com trabalho no executor a tela pergunta a cada 5s (a leitura e o
// fechamento levam ~30s-1min); sem nada esperando, a cada 30s, só para a lista
// acompanhar filhos que fecharam na consulta automática.
const INTERVALO_ATIVO_MS = 5000
const INTERVALO_QUIETO_MS = 30000

// Avisos que o operador dispensou (ids). É conveniência por navegador: se o
// armazenamento falhar (aba anônima, dado bloqueado), o aviso só volta a
// aparecer — nada se perde, por isso o try/catch engole o erro.
const CHAVE_DISPENSADOS = 'fechamento.avisos-dispensados'
function lerDispensados() {
  try {
    return new Set(JSON.parse(localStorage.getItem(CHAVE_DISPENSADOS) || '[]'))
  } catch {
    return new Set()
  }
}
function gravarDispensados(ids) {
  // Guarda só os 50 mais recentes: os ids crescem, e um aviso velho não
  // volta de qualquer jeito (sucesso some em minutos, erro no dia seguinte).
  try {
    localStorage.setItem(CHAVE_DISPENSADOS, JSON.stringify([...ids].slice(-50)))
  } catch { /* só conveniência */ }
}

/** O que responderam no filho, do artigo mais novo para o mais antigo. */
function Respostas({ respostas }) {
  const artigos = respostas?.artigos || []
  if (!artigos.length) return <p className="text-xs text-zinc-500">O filho não tem artigos legíveis.</p>
  return (
    <ol className="space-y-3">
      {artigos.map((a, i) => (
        <li key={`${a.numero}-${i}`} className="rounded-lg bg-zinc-950/60 p-3
                                               shadow-[0_0_0_1px_rgba(255,255,255,0.05)]">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs text-zinc-400 mb-1.5">
            <span className="font-mono text-zinc-500">#{a.numero}</span>
            <span className="font-medium text-zinc-200">{a.remetente || '—'}</span>
            <span>{a.criado}</span>
            {a.assunto && <span className="text-zinc-500 truncate">· {a.assunto}</span>}
          </div>
          {/* `whitespace-pre-wrap`: as respostas vêm de e-mail e quebras de
              linha carregam sentido (lista de postes, endereço). */}
          <p className="text-sm text-zinc-200 whitespace-pre-wrap break-words leading-relaxed">
            {a.texto || <span className="text-zinc-500">(sem texto)</span>}
          </p>
        </li>
      ))}
    </ol>
  )
}

/** Painel de aprovação: automático (texto do sistema) ou manual (editável). */
function PainelFechar({ candidato, aoAprovar, aoFechar }) {
  const [modo, definirModo] = useState('automatico')
  const [previa, definirPrevia] = useState(null)
  const [assunto, definirAssunto] = useState('')
  const [texto, definirTexto] = useState('')
  const [erro, definirErro] = useState('')
  const [enviando, definirEnviando] = useState(false)

  useEffect(() => {
    let vivo = true
    api.previaFechamento(candidato.chamado_pai)
      .then((p) => {
        if (!vivo) return
        definirPrevia(p)
        definirAssunto(p.assunto)
        definirTexto(p.texto)
      })
      .catch((e) => vivo && definirErro(e.message))
    return () => { vivo = false }
  }, [candidato.chamado_pai])

  async function aprovar() {
    definirErro('')
    if (modo === 'manual') {
      const problema = erroDoManual(assunto, texto)
      if (problema) { definirErro(problema); return }
    }
    // Escrita no OTRS que não se desfaz pela tela: a confirmação diz o que vai
    // acontecer, com o número, para o clique não ser no chamado errado.
    if (!window.confirm(`Fechar o chamado PAI ${candidato.chamado_pai} no OTRS?\n\n` +
                        `Estado: ${ESTADO_FECHAMENTO}\nCausa raiz: ${CAUSA_RAIZ}\n` +
                        `Modo: ${modo === 'automatico' ? 'automático' : 'manual'}`)) return
    definirEnviando(true)
    try {
      await api.aprovarFechamento(corpoDoPedido(candidato.chamado_pai, modo, assunto, texto))
      aoAprovar()
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirEnviando(false)
    }
  }

  const manual = modo === 'manual'
  return (
    <div className="mt-4 rounded-xl bg-zinc-950/60 p-4 space-y-4
                    shadow-[0_0_0_1px_rgba(255,255,255,0.06)]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="radiogroup" aria-label="Modo de fechamento"
             className="inline-flex rounded-lg bg-zinc-900 p-1 gap-1">
          {[['automatico', 'Automático'], ['manual', 'Manual']].map(([id, rotulo]) => (
            <button key={id} type="button" role="radio" aria-checked={modo === id}
                    onClick={() => definirModo(id)}
                    className={`px-3.5 py-1.5 rounded-md text-[13px] font-medium transition-colors ${
                      modo === id ? 'bg-indigo-600 text-white' : 'text-zinc-400 hover:text-zinc-100'}`}>
              {rotulo}
            </button>
          ))}
        </div>
        <p className="text-xs text-zinc-400">
          Estado <strong className="text-zinc-200">{ESTADO_FECHAMENTO}</strong> · Causa raiz{' '}
          <strong className="text-zinc-200">{CAUSA_RAIZ}</strong>
        </p>
      </div>

      {!previa && !erro && <p className="text-sm text-zinc-400 flex items-center gap-2"><Girando /> Montando o texto…</p>}

      {previa && (
        <>
          <div>
            <Rotulo htmlFor={`assunto-${candidato.chamado_pai}`}>Assunto</Rotulo>
            <input id={`assunto-${candidato.chamado_pai}`} className={CAMPO}
                   value={manual ? assunto : previa.assunto} readOnly={!manual}
                   onChange={(e) => definirAssunto(e.target.value)} />
          </div>
          <div>
            <Rotulo htmlFor={`texto-${candidato.chamado_pai}`}>Texto</Rotulo>
            <textarea id={`texto-${candidato.chamado_pai}`} rows={5}
                      className={`${CAMPO} font-sans leading-relaxed`}
                      value={manual ? texto : previa.texto} readOnly={!manual}
                      onChange={(e) => definirTexto(e.target.value)} />
            <p className={DICA}>
              {manual
                ? 'Edite à vontade: é exatamente isto que vai para o OTRS.'
                : 'Texto padrão. A data e a hora finais são as do momento em que você aprova.'}
            </p>
          </div>
        </>
      )}

      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}

      <div className="flex flex-wrap justify-end gap-2">
        <Botao variante="fantasma" tamanho="sm" onClick={aoFechar}>Cancelar</Botao>
        <Botao variante="primario" tamanho="sm" icone={enviando ? undefined : Send}
               onClick={aprovar} disabled={enviando || !previa}>
          {enviando && <Girando className="w-3.5 h-3.5" />}
          Aprovar e fechar pai
        </Botao>
      </div>
    </div>
  )
}

function Candidato({ c, modelos, aoMudar }) {
  const [abertoFechar, definirAbertoFechar] = useState(false)
  const [verRespostas, definirVerRespostas] = useState(false)
  const [erro, definirErro] = useState('')
  const selo = seloDoPedido(c.fechamento)
  const leitura = situacaoDasRespostas(c.respostas)

  async function lerRespostas() {
    definirErro('')
    definirVerRespostas(true)
    try {
      await api.pedirRespostas(c.chamado_pai)
      aoMudar()
    } catch (e) {
      definirErro(e.message)
    }
  }

  async function cancelar() {
    if (!window.confirm(`Cancelar o fechamento aprovado do pai ${c.chamado_pai}?`)) return
    try {
      await api.cancelarFechamento(c.fechamento.id)
      aoMudar()
    } catch (e) {
      definirErro(e.message)
    }
  }

  const url = (n, id) => urlDoChamado(n, id, modelos.numero, modelos.id)
  return (
    <li className={`${SUPERFICIE} p-4`}>
      <div className="flex flex-col lg:flex-row lg:items-start gap-3 justify-between">
        <div className="min-w-0 space-y-1.5">
          <p className="font-medium text-zinc-100 break-words">{c.assunto}</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-400">
            <span className="tabular-nums">{c.data_criacao}</span>
            <span className="whitespace-nowrap">Pai{' '}
              <NumeroChamado href={url(c.chamado_pai, c.ticket_id_pai)}>{c.chamado_pai}</NumeroChamado>
              {' '}<Selo tom="ok">aberto</Selo></span>
            <span className="whitespace-nowrap">Filho{' '}
              <NumeroChamado href={url(c.chamado_filho, c.ticket_id_filho)}>{c.chamado_filho}</NumeroChamado>
              {' '}<Selo tom="erro">{c.estado_filho || 'fechado'}</Selo></span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {selo && (
            <Selo tom={selo.tom}>{selo.girando && <Girando className="w-3 h-3" />}{selo.texto}</Selo>
          )}
          {c.fechamento?.status === 'pendente' && (
            <Botao variante="perigo" tamanho="sm" icone={X} onClick={cancelar}>Cancelar</Botao>
          )}
          {leitura === 'lidas' ? (
            <Botao variante="secundario" tamanho="sm" icone={verRespostas ? ChevronUp : ChevronDown}
                   onClick={() => definirVerRespostas(!verRespostas)}>
              Resposta do filho
            </Botao>
          ) : (
            <Botao variante="secundario" tamanho="sm"
                   icone={leitura === 'lendo' ? undefined : MessageSquare}
                   onClick={lerRespostas} disabled={leitura === 'lendo'}>
              {leitura === 'lendo' && <Girando className="w-3.5 h-3.5" />}
              {leitura === 'lendo' ? 'Lendo o filho…' : 'Ver resposta do filho'}
            </Botao>
          )}
          {!abertoFechar && (
            <Botao variante="primario" tamanho="sm" icone={ClipboardCheck}
                   onClick={() => definirAbertoFechar(true)} disabled={!c.pode_fechar}
                   title={c.pode_fechar ? undefined
                     : (c.fechamento ? 'Já há um fechamento aprovado' : 'Sem o TicketID do pai ainda')}>
              Fechar pai
            </Botao>
          )}
        </div>
      </div>

      {erro && <Aviso tom="erro" icone={AlertCircle} className="mt-3">{erro}</Aviso>}
      {leitura === 'erro' && (
        <Aviso tom="erro" icone={AlertCircle} className="mt-3">
          Não consegui ler o filho: {c.respostas.erro}{' '}
          <button type="button" className="underline" onClick={lerRespostas}>Tentar de novo</button>
        </Aviso>
      )}
      {leitura === 'lidas' && verRespostas && (
        <div className="mt-4 space-y-2">
          <p className="text-xs text-zinc-500 flex items-center gap-2">
            Lido do OTRS em {new Date(c.respostas.lido_em).toLocaleString('pt-BR')}
            <button type="button" onClick={lerRespostas}
                    className="inline-flex items-center gap-1 text-indigo-400 hover:text-indigo-300">
              <RefreshCw className="w-3 h-3" aria-hidden="true" /> ler de novo
            </button>
          </p>
          <Respostas respostas={c.respostas} />
        </div>
      )}

      {abertoFechar && c.pode_fechar && (
        <PainelFechar candidato={c}
                      aoAprovar={() => { definirAbertoFechar(false); aoMudar() }}
                      aoFechar={() => definirAbertoFechar(false)} />
      )}
    </li>
  )
}

function Dispensar({ aoClicar }) {
  return (
    <button type="button" onClick={aoClicar} aria-label="Dispensar aviso" title="Dispensar"
            className="float-right ml-3 text-zinc-400 hover:text-zinc-100">
      <X className="w-4 h-4" aria-hidden="true" />
    </button>
  )
}

export default function Fechamento() {
  const [visao, definirVisao] = useState(null)
  const [modelos, definirModelos] = useState({ numero: '', id: '' })
  const [erro, definirErro] = useState('')
  const [dispensados, definirDispensados] = useState(lerDispensados)
  const [lendoTodos, definirLendoTodos] = useState(false)
  const [resumoTodos, definirResumoTodos] = useState('')
  const relogio = useRef(null)

  const carregar = useCallback(async () => {
    try {
      definirVisao(await api.fechamentos())
      definirErro('')
    } catch (e) {
      definirErro(e.message)
    }
  }, [])

  useEffect(() => {
    carregar()
    api.status().then((s) => definirModelos({ numero: s.url_chamado || '', id: s.url_chamado_id || '' }))
      .catch(() => {})
  }, [carregar])

  // Atualização silenciosa, mais rápida enquanto há algo esperando o executor.
  const ativo = haTrabalhoEmCurso(visao)
  useEffect(() => {
    relogio.current = setInterval(carregar, ativo ? INTERVALO_ATIVO_MS : INTERVALO_QUIETO_MS)
    return () => clearInterval(relogio.current)
  }, [carregar, ativo])

  function dispensar(id) {
    const novos = new Set(dispensados).add(id)
    definirDispensados(novos)
    gravarDispensados(novos)
  }

  async function lerTodos() {
    definirLendoTodos(true)
    definirResumoTodos('')
    try {
      const r = await api.pedirRespostasDeTodos()
      const partes = [`${r.pedidos} filho(s) na fila de leitura`]
      if (r.ja_pedidos) partes.push(`${r.ja_pedidos} já estava(m) sendo lido(s)`)
      if (r.sem_ticket_id?.length) {
        partes.push(`sem TicketID ainda: ${r.sem_ticket_id.join(', ')}`)
      }
      definirResumoTodos(partes.join(' · '))
      carregar()
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirLendoTodos(false)
    }
  }

  if (!visao && !erro) return <Vazio>Carregando…</Vazio>

  const candidatos = visao?.candidatos || []
  const algumLendo = candidatos.some((c) => situacaoDasRespostas(c.respostas) === 'lendo')
  const hoje = resultadosParaAvisar(visao?.recentes, new Date(), dispensados)
  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}

      <Cartao icone={ClipboardCheck} titulo="Pais prontos para fechar">
        <p className="text-sm text-zinc-400 leading-relaxed">
          Troca de Postes com o <strong className="text-zinc-200">filho já fechado</strong> e o
          pai ainda aberto. Confira a resposta do filho, escolha o modo e aprove — quem fecha
          no OTRS é o robô, em seguida, e esta tela acompanha sozinha.
        </p>
        {candidatos.length > 0 && (
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Botao variante="secundario" tamanho="sm" icone={lendoTodos || algumLendo ? undefined : RefreshCw}
                   onClick={lerTodos} disabled={lendoTodos || algumLendo}
                   title="Lê a resposta de todos os filhos numa sessão só do OTRS">
              {(lendoTodos || algumLendo) && <Girando className="w-3.5 h-3.5" />}
              {algumLendo ? 'Lendo os filhos…' : 'Ler resposta de todos os filhos'}
            </Botao>
            {resumoTodos && <span className={DICA}>{resumoTodos}</span>}
          </div>
        )}
      </Cartao>

      {hoje.length > 0 && (
        <section aria-label="Fechamentos de hoje" className="space-y-2">
          {hoje.map((r) => r.status === 'concluido' ? (
            <Aviso key={r.id} tom="ok" icone={CheckCircle2}>
              <Dispensar aoClicar={() => dispensar(r.id)} />
              Pai <strong>{r.chamado_pai}</strong> fechado ({r.estado_lido}) às{' '}
              {new Date(r.concluido_em).toLocaleTimeString('pt-BR')}, aprovado por{' '}
              {r.pedido_por || '?'}.
            </Aviso>
          ) : (
            <Aviso key={r.id} tom="erro" icone={AlertCircle}>
              <Dispensar aoClicar={() => dispensar(r.id)} />
              Pai <strong>{r.chamado_pai}</strong> NÃO fechou: {r.erro}
            </Aviso>
          ))}
        </section>
      )}

      {candidatos.length === 0 ? (
        <Vazio>Nenhum pai pronto para fechar agora.</Vazio>
      ) : (
        <ul className="space-y-3" aria-label="Chamados para fechar">
          {candidatos.map((c) => (
            <Candidato key={c.chamado_pai} c={c} modelos={modelos} aoMudar={carregar} />
          ))}
        </ul>
      )}
    </>
  )
}
