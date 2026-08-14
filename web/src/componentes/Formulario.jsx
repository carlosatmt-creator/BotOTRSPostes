import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api.js'
import PainelExecucao from './PainelExecucao.jsx'
import Agendamento from './Agendamento.jsx'
import { TIPO_TROCA_POSTES, perfilDoTipo, validarDetalhado } from '../tipos-servico.js'
import {
  AlertCircle, Building2, CalendarClock, CheckCircle2, ClipboardList, Clock,
  File as FileIcon, Layers, Loader2, Mail, MessageSquare, Paperclip, Play, X,
} from 'lucide-react'
import {
  Aviso, Botao, CAMPO, CaixaDeMarcar, Cartao, DICA, Linha, MARCADOR, ROTULO, Rotulo,
} from '../ui.jsx'

const hoje = () => new Date().toISOString().slice(0, 10)
const paraBR = (iso) => iso.split('-').reverse().join('/')

/**
 * Formulário de abertura de chamado, usado pelas DUAS abas.
 *
 * `tiposOferecidos` vazio (o padrão) = aba Troca de Postes, exatamente como
 * antes da v1.45.0. Preenchido = aba Notificações e Mutirões, que mostra a
 * escolha do tipo no topo e esconde os campos que aqueles tipos não têm.
 *
 * Um componente parametrizado, e não dois: 80% do formulário é igual, e uma
 * cópia significaria corrigir cada bug em dois lugares — com o segundo
 * sempre esquecido.
 */
export default function Formulario({ aoMudarAgendamentos, tiposOferecidos = [] }) {
  const [tipoServico, definirTipoServico] = useState(
    tiposOferecidos[0] || TIPO_TROCA_POSTES)
  const perfil = perfilDoTipo(tipoServico)
  const [cidadesPorEmpresa, definirCidades] = useState({})
  const [empresa, definirEmpresa] = useState('OnNet')
  const [cidade, definirCidade] = useState('')
  const [dataObra, definirDataObra] = useState(hoje())
  const [horario, definirHorario] = useState('')
  const [horarioLido, definirHorarioLido] = useState(null)
  const [qtdNaoInformada, definirQtdNaoInformada] = useState(false)
  const [qtdPostes, definirQtdPostes] = useState('1')
  const [origem, definirOrigem] = useState('whatsapp')
  const [assunto, definirAssunto] = useState('')
  const [assuntoTocado, definirAssuntoTocado] = useState(false)
  const [localizacao, definirLocalizacao] = useState('')
  const [texto, definirTexto] = useState('')
  const [enviarWhats, definirEnviarWhats] = useState(false)
  const [agendar, definirAgendar] = useState(false)
  const [dataAg, definirDataAg] = useState('')
  const [horaAg, definirHoraAg] = useState('')
  const [arquivos, definirArquivos] = useState([])
  const [enviandoAnexo, definirEnviandoAnexo] = useState(false)
  // `[{campo, mensagem}]`: o campo permite marcar o input culpado.
  const [erros, definirErros] = useState([])
  // Para onde o foco vai quando a validação recusa. Sem isto, quem clica
  // em 'Iniciar Automação' no fim do formulário fica com o foco no botão
  // enquanto o erro aparece lá no topo — invisível para quem não vê a tela.
  const resumoDeErros = useRef(null)
  // Só a validação move o foco. Sem esta marca, QUALQUER mudança em `erros`
  // roubaria o foco — inclusive um erro de rede chegando enquanto a pessoa
  // digita noutro campo.
  const deveFocarErro = useRef(false)
  const [sucesso, definirSucesso] = useState(null)
  const [execucaoId, definirExecucaoId] = useState(null)
  const [salvando, definirSalvando] = useState(false)

  // Props de acessibilidade de um campo com erro: marca como inválido e
  // aponta para a linha correspondente do resumo.
  const comErro = (id) => (erros.some((e) => e.campo === id)
    ? { 'aria-invalid': 'true', 'aria-describedby': `erro-${id}` }
    : {})

  useEffect(() => {
    api.cidades().then(definirCidades)
      .catch((e) => definirErros([{ campo: null, mensagem: e.message }]))
  }, [])

  const cidades = useMemo(
    () => Object.keys(cidadesPorEmpresa[empresa] || {}).sort((a, b) => a.localeCompare(b, 'pt-BR')),
    [cidadesPorEmpresa, empresa],
  )
  const regiao = cidadesPorEmpresa[empresa]?.[cidade] || ''

  // Trocar de empresa invalida a cidade: as listas não se sobrepõem, e manter
  // a anterior mandaria o chamado para a fila errada.
  useEffect(() => { definirCidade('') }, [empresa])

  // O assunto tem um padrão, mas para de ser sugerido assim que o operador
  // digita o dele — sobrescrever o que a pessoa escreveu é pior que não ajudar.
  useEffect(() => {
    if (assuntoTocado) return
    // Vindo de e-mail o assunto nasce vazio de propósito: o operador cola o
    // assunto do próprio e-mail, que é o que a equipe reconhece.
    if (!cidade) { definirAssunto(''); return }
    // Nas abas sem "origem" (Notificações e Mutirões) o assunto sempre nasce
    // sugerido: não existe o caso "veio de e-mail, o operador cola o dele".
    if (!perfil.temOrigem) {
      definirAssunto(`${perfil.rotulo} ${paraBR(dataObra)} - ${cidade}`)
      return
    }
    definirAssunto(origem === 'whatsapp'
      ? `Troca de postes ${paraBR(dataObra)} - ${cidade}`
      : '')
  }, [cidade, dataObra, origem, assuntoTocado, perfil.temOrigem, perfil.rotulo])

  // O horário é texto livre ("7 as 16h", "manhã"). Mostrar o que a API
  // entendeu evita a surpresa de agendar para uma hora que não era a esperada.
  useEffect(() => {
    if (!horario.trim()) { definirHorarioLido(null); return }
    const t = setTimeout(() => {
      api.lerHorario(horario).then((r) => definirHorarioLido(r)).catch(() => definirHorarioLido(null))
    }, 400)
    return () => clearTimeout(t)
  }, [horario])

  // `useEffect` e não `requestAnimationFrame`: o rAF dispara antes de o React
  // confirmar o DOM, então o `ref` do resumo ainda era null e o foco não saía
  // do botão. Foi exatamente o que aconteceu na primeira versão disto.
  useEffect(() => {
    if (erros.length && deveFocarErro.current) {
      deveFocarErro.current = false
      resumoDeErros.current?.focus()
    }
  }, [erros])

  async function anexar(evento) {
    const escolhidos = Array.from(evento.target.files || [])
    if (!escolhidos.length) return
    definirEnviandoAnexo(true)
    definirErros([])
    // `allSettled`, não `all`: com vários arquivos escolhidos de uma vez, um
    // só que falhe (extensão recusada, upload interrompido) não pode jogar
    // fora os que JÁ subiram — eles ficaram gravados em `temp_uploads/` no
    // servidor, e com `Promise.all` o catch descartava os ids de todos,
    // inclusive dos que deram certo. A pessoa via "falhou" e reenviava os
    // mesmos arquivos de novo, duplicando o que já tinha ido.
    const resultados = await Promise.allSettled(escolhidos.map(async (a) => ({
      nome: a.name, ...(await api.enviarAnexo(a)),
    })))
    const enviados = resultados
      .filter((r) => r.status === 'fulfilled')
      .map((r) => r.value)
    const falhas = resultados.filter((r) => r.status === 'rejected')
    if (enviados.length) definirArquivos((atuais) => [...atuais, ...enviados])
    if (falhas.length) {
      definirErros(falhas.map((f) => ({
        campo: 'anexos', mensagem: `Falha ao enviar anexo: ${f.reason.message}`,
      })))
    }
    definirEnviandoAnexo(false)
    evento.target.value = ''
  }

  function limpar() {
    definirCidade(''); definirHorario(''); definirAssunto(''); definirAssuntoTocado(false)
    definirLocalizacao(''); definirTexto(''); definirArquivos([]); definirEnviarWhats(false)
    definirQtdPostes('1'); definirQtdNaoInformada(false)
    definirOrigem('whatsapp'); definirDataAg(''); definirHoraAg('')
  }

  async function enviar() {
    const problemas = validarDetalhado(tipoServico, {
      cidade, assunto, localizacao, agendar, dataAg, horaAg, qtdPostes, qtdNaoInformada,
    })
    if (problemas.length) {
      definirErros(problemas)
      definirSucesso(null)
      deveFocarErro.current = true
      return
    }

    definirErros([]); definirSalvando(true)
    const dados = {
      empresa, cidade, tipo_servico: tipoServico,
      data_obra: dataObra, assunto: assunto.trim(),
      localizacao: localizacao.trim(), texto,
      // Campo que o tipo não tem vai no valor neutro em vez de sumir: mandar
      // sobra de um tipo anterior — um horário digitado antes de trocar para
      // Notificação — acabaria no corpo de um chamado que não deveria tê-lo.
      horario: perfil.temHorario ? horario : '',
      qtd_postes: !perfil.temQtdPostes ? 'Não informada'
        : (qtdNaoInformada ? 'Não informada' : String(qtdPostes)),
      enviar_whatsapp: enviarWhats,
      anexos: arquivos.map((a) => a.id),
    }
    try {
      if (agendar && perfil.agendavel) {
        const criado = await api.criarAgendamento({
          ...dados, executar_em: new Date(`${dataAg}T${horaAg}`).toISOString(),
        })
        definirSucesso(`Agendamento #${criado.id} salvo para ${new Date(criado.executar_em).toLocaleString('pt-BR')}.`)
        aoMudarAgendamentos?.()
      } else {
        const execucao = await api.criarExecucao(dados)
        definirExecucaoId(execucao.id)
        definirSucesso(null)
      }
      limpar()
    } catch (e) {
      definirErros([{ campo: null, mensagem: e.message }])
    } finally {
      definirSalvando(false)
    }
  }

  return (
    <>
      {erros.length > 0 && (
        <Aviso tom="erro" icone={AlertCircle}>
          {/* `tabIndex={-1}` torna o resumo focável por código sem entrar na
              ordem de tabulação — é o alvo para onde o foco salta quando a
              validação recusa. */}
          <div ref={resumoDeErros} tabIndex={-1} className="focus:outline-none">
            <strong className="font-semibold">
              Corrija antes de continuar ({erros.length}):
            </strong>
            <ul className="list-disc pl-5 mt-1.5 space-y-0.5">
              {erros.map((e, i) => (
                <li key={i} id={e.campo ? `erro-${e.campo}` : undefined}>{e.mensagem}</li>
              ))}
            </ul>
          </div>
        </Aviso>
      )}
      {sucesso && <Aviso tom="ok" icone={CheckCircle2}>{sucesso}</Aviso>}
      {execucaoId && <PainelExecucao id={execucaoId} aoFechar={() => definirExecucaoId(null)} />}

      {tiposOferecidos.length > 0 && (
        <Cartao icone={Layers} titulo="Tipo de serviço">
          {/* Visualmente checkbox, por pedido — mas com comportamento de
              escolha única: marcar um desmarca o outro. Os dois tipos levam a
              campos diferentes, e marcar ambos não teria significado. */}
          <div className="flex flex-wrap gap-x-8 gap-y-3">
            {tiposOferecidos.map((t) => (
              <CaixaDeMarcar key={t} id={`tipo-${t}`} checked={tipoServico === t}
                             onChange={() => definirTipoServico(t)}>
                {perfilDoTipo(t).rotulo}
              </CaixaDeMarcar>
            ))}
          </div>
        </Cartao>
      )}

      <Cartao icone={Building2} titulo="Empresa e local">
        <Linha>
          <div>
            <Rotulo htmlFor="empresa">Empresa</Rotulo>
            <select id="empresa" className={CAMPO} value={empresa}
                    onChange={(e) => definirEmpresa(e.target.value)}>
              {Object.keys(cidadesPorEmpresa).sort().map((e) => <option key={e}>{e}</option>)}
            </select>
          </div>
          <div>
            <Rotulo htmlFor="cidade">Cidade</Rotulo>
            <select id="cidade" className={CAMPO} required {...comErro('cidade')} value={cidade}
                    onChange={(e) => definirCidade(e.target.value)}>
              <option value="">Selecione…</option>
              {cidades.map((c) => <option key={c}>{c}</option>)}
            </select>
            {regiao && (
              <p className={DICA}>
                Regional identificada: <strong className="text-zinc-300">{regiao}</strong>
              </p>
            )}
          </div>
        </Linha>

        <Linha className="mt-4">
          <div>
            <Rotulo htmlFor="data">{perfil.rotuloData}</Rotulo>
            <input id="data" type="date" className={CAMPO} value={dataObra}
                   onChange={(e) => definirDataObra(e.target.value)} />
          </div>
          {perfil.temHorario && (
            <div>
              <Rotulo htmlFor="horario">Horário (texto livre)</Rotulo>
              <input id="horario" className={CAMPO} value={horario}
                     placeholder="ex.: 08:00 às 17:00"
                     onChange={(e) => definirHorario(e.target.value)} />
              {horarioLido && (
                <p className={DICA}>
                  Entendido como <strong className="text-zinc-300">{horarioLido.usado}</strong>
                  {!horarioLido.horario_lido && ' (nada legível no texto; usando o padrão)'}
                </p>
              )}
            </div>
          )}
        </Linha>

        {perfil.temQtdPostes && (
          <Linha className="mt-4 items-end">
            <div>
              <Rotulo htmlFor="qtd">Quantidade de postes</Rotulo>
              <input id="qtd" type="number" min="1" className={CAMPO} value={qtdPostes}
                     disabled={qtdNaoInformada} {...comErro('qtd')}
                     onChange={(e) => definirQtdPostes(e.target.value)} />
            </div>
            <CaixaDeMarcar id="qtd-nao-informada" checked={qtdNaoInformada}
                           className="pb-2.5"
                           onChange={(e) => definirQtdNaoInformada(e.target.checked)}>
              Quantidade não informada
            </CaixaDeMarcar>
          </Linha>
        )}
      </Cartao>

      <Cartao icone={ClipboardList} titulo="Detalhes do chamado" className="space-y-4">
        {/* A origem decide só o assunto padrão: vindo do grupo de WhatsApp o
            texto é sempre o mesmo, então vale sugerir; vindo de e-mail o
            operador cola o assunto do próprio e-mail. */}
        {perfil.temOrigem && (
          <div>
            <span className={ROTULO}>Origem da solicitação</span>
            <div className="flex flex-wrap gap-x-8 gap-y-3">
              <label className="flex items-center gap-2 text-sm text-zinc-300
                                hover:text-zinc-100 cursor-pointer">
                <input type="radio" name="origem" className={MARCADOR}
                       checked={origem === 'whatsapp'}
                       onChange={() => definirOrigem('whatsapp')} />
                <MessageSquare className="w-4 h-4 text-emerald-400" aria-hidden="true" />
                Grupo WhatsApp
              </label>
              <label className="flex items-center gap-2 text-sm text-zinc-300
                                hover:text-zinc-100 cursor-pointer">
                <input type="radio" name="origem" className={MARCADOR}
                       checked={origem === 'email'}
                       onChange={() => definirOrigem('email')} />
                <Mail className="w-4 h-4 text-blue-400" aria-hidden="true" />
                E-mail
              </label>
            </div>
          </div>
        )}

        <div>
          <Rotulo htmlFor="assunto">Assunto do ticket</Rotulo>
          <input id="assunto" className={CAMPO} required {...comErro('assunto')} value={assunto}
                 onChange={(e) => { definirAssunto(e.target.value); definirAssuntoTocado(true) }} />
        </div>
        <div>
          <Rotulo htmlFor="texto">Detalhes adicionais da solicitação</Rotulo>
          <textarea id="texto" rows="3" className={`${CAMPO} resize-y min-h-24`} value={texto}
                    placeholder="Digite aqui os detalhes adicionais…"
                    onChange={(e) => definirTexto(e.target.value)} />
        </div>
        <div>
          <Rotulo htmlFor="local">Link ou geolocalização</Rotulo>
          <input id="local" className={CAMPO} required {...comErro('local')} value={localizacao}
                 placeholder="https://maps.google.com/?q=…"
                 onChange={(e) => definirLocalizacao(e.target.value)} />
        </div>

        <div className="pt-4 border-t border-zinc-800/60">
          <span className={ROTULO}>Anexos (imagens ou PDF)</span>
          {/* O botão nativo do `input type=file` traz o texto do NAVEGADOR — em
              português de Portugal vira "Escolher Ficheiros / Nenhum ficheiro
              selecionado", e não há como traduzir isso por HTML. A saída é
              esconder o input e usar o próprio `label` como botão: o clique no
              label abre o seletor igual, e o texto ao lado é nosso.
              `sr-only` em vez de `hidden` — assim o campo continua alcançável
              pelo teclado e anunciado por leitor de tela. */}
          <div className="flex items-center gap-3 flex-wrap">
            <input id="anexos" type="file" multiple accept=".png,.jpg,.jpeg,.pdf"
                   onChange={anexar} className="sr-only peer" />
            <label htmlFor="anexos"
                   className="inline-flex items-center gap-2 bg-zinc-800 hover:bg-zinc-700
                              text-zinc-200 border border-zinc-700 rounded-lg px-4 py-2
                              text-xs font-medium cursor-pointer transition-colors
                              peer-focus-visible:outline peer-focus-visible:outline-2
                              peer-focus-visible:outline-indigo-500 peer-focus-visible:outline-offset-2">
              <Paperclip className="w-4 h-4" aria-hidden="true" />
              Escolher arquivos
            </label>
            <span className="text-xs text-zinc-500">
              {arquivos.length === 0
                ? 'Nenhum arquivo selecionado'
                : `${arquivos.length} arquivo${arquivos.length > 1 ? 's' : ''} selecionado${arquivos.length > 1 ? 's' : ''}`}
            </span>
          </div>
          <p className={DICA}>
            Imagens aparecem no corpo do chamado; PDFs vão como anexo. O WhatsApp leva
            um anexo, com preferência para a imagem.
          </p>
          {enviandoAnexo && (
            <p className="text-xs text-indigo-400 mt-1.5 flex items-center gap-1.5">
              <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" /> Enviando…
            </p>
          )}
          {arquivos.length > 0 && (
            <ul className="mt-3 space-y-1.5">
              {arquivos.map((a) => (
                <li key={a.id}
                    className="flex items-center justify-between gap-3 bg-zinc-950
                               border border-zinc-800 rounded-lg px-3 py-2 text-xs">
                  <span className="flex items-center gap-2 min-w-0 text-zinc-300">
                    <FileIcon className="w-3.5 h-3.5 text-zinc-500 shrink-0" aria-hidden="true" />
                    <span className="truncate">{a.nome_original || a.nome}</span>
                    <span className="text-zinc-600 shrink-0 tabular-nums">
                      {Math.round((a.tamanho || 0) / 1024)} KB
                    </span>
                  </span>
                  <button type="button"
                          onClick={() => definirArquivos((l) => l.filter((x) => x.id !== a.id))}
                          className="text-zinc-500 hover:text-rose-400 transition-colors shrink-0"
                          aria-label={`Remover ${a.nome_original || a.nome}`}>
                    <X className="w-4 h-4" aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="pt-4 border-t border-zinc-800/60">
          <CaixaDeMarcar id="avisar-whats" checked={enviarWhats}
                         onChange={(e) => definirEnviarWhats(e.target.checked)}>
            <MessageSquare className="w-4 h-4 text-emerald-400" aria-hidden="true" />
            Avisar o supervisor por WhatsApp
          </CaixaDeMarcar>
        </div>

        {perfil.agendavel ? (
          <Agendamento
            agendar={agendar} definirAgendar={definirAgendar}
            dataObra={dataObra} horarioTexto={horario}
            horarioLido={horarioLido?.horario_lido || null}
            dataAg={dataAg} definirDataAg={definirDataAg}
            horaAg={horaAg} definirHoraAg={definirHoraAg}
          />
        ) : (
          <Aviso tom="info" icone={Clock}>
            O chamado de <strong className="font-semibold">{perfil.rotulo}</strong> é criado{' '}
            <strong className="font-semibold">agora</strong>, sem agendamento: a data acima
            é o prazo para responder, e adiar a abertura consumiria justamente esse prazo.
          </Aviso>
        )}

        <div className="pt-2 flex justify-end">
          <Botao variante="primario" tamanho="lg" onClick={enviar}
                 icone={(agendar && perfil.agendavel) ? CalendarClock : Play}
                 className="w-full sm:w-auto"
                 disabled={salvando || enviandoAnexo}>
            {salvando ? 'Enviando…'
              : (agendar && perfil.agendavel) ? 'Agendar chamado' : 'Iniciar Automação'}
          </Botao>
        </div>
      </Cartao>
    </>
  )
}
