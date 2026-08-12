import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import PainelExecucao from './PainelExecucao.jsx'
import Agendamento from './Agendamento.jsx'
import {
  TIPOS_DA_ABA_NOTIFICACOES, TIPO_NOTIFICACAO, TIPO_TROCA_POSTES,
  perfilDoTipo, validarFormulario,
} from '../tipos-servico.js'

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
  const [erros, definirErros] = useState([])
  const [sucesso, definirSucesso] = useState(null)
  const [execucaoId, definirExecucaoId] = useState(null)
  const [salvando, definirSalvando] = useState(false)

  useEffect(() => {
    api.cidades().then(definirCidades).catch((e) => definirErros([e.message]))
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

  async function anexar(evento) {
    const escolhidos = Array.from(evento.target.files || [])
    if (!escolhidos.length) return
    definirEnviandoAnexo(true)
    definirErros([])
    try {
      // Sobe assim que a pessoa escolhe: quando o formulário for enviado, só
      // os ids viajam, em JSON limpo.
      const enviados = await Promise.all(escolhidos.map(async (a) => ({
        nome: a.name, ...(await api.enviarAnexo(a)),
      })))
      definirArquivos((atuais) => [...atuais, ...enviados])
    } catch (e) {
      definirErros([`Falha ao enviar anexo: ${e.message}`])
    } finally {
      definirEnviandoAnexo(false)
      evento.target.value = ''
    }
  }

  function limpar() {
    definirCidade(''); definirHorario(''); definirAssunto(''); definirAssuntoTocado(false)
    definirLocalizacao(''); definirTexto(''); definirArquivos([]); definirEnviarWhats(false)
    definirQtdPostes('1'); definirQtdNaoInformada(false)
    definirOrigem('whatsapp'); definirDataAg(''); definirHoraAg('')
  }

  async function enviar() {
    const problemas = validarFormulario(tipoServico, {
      cidade, assunto, localizacao, agendar, dataAg, horaAg,
    })
    if (problemas.length) { definirErros(problemas); definirSucesso(null); return }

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
      definirErros([e.message])
    } finally {
      definirSalvando(false)
    }
  }

  return (
    <>
      {erros.length > 0 && (
        <div className="aviso erro">
          Corrija antes de continuar:
          <ul>{erros.map((e, i) => <li key={i}>{e}</li>)}</ul>
        </div>
      )}
      {sucesso && <div className="aviso ok">{sucesso}</div>}
      {execucaoId && <PainelExecucao id={execucaoId} aoFechar={() => definirExecucaoId(null)} />}

      {tiposOferecidos.length > 0 && (
        <div className="cartao">
          <h2>🗂️ Tipo de serviço</h2>
          {/* Visualmente checkbox, por pedido — mas com comportamento de
              escolha única: marcar um desmarca o outro. Os dois tipos levam a
              campos diferentes, e marcar ambos não teria significado. */}
          <div className="opcoes">
            {tiposOferecidos.map((t) => (
              <label className="checkbox" key={t}>
                <input type="checkbox" checked={tipoServico === t}
                       onChange={() => definirTipoServico(t)} />
                {perfilDoTipo(t).rotulo}
              </label>
            ))}
          </div>
        </div>
      )}

      <div className="cartao">
        <h2>🏢 Empresa e local</h2>
        <div className="linha">
          <div className="campo">
            <label htmlFor="empresa">Empresa</label>
            <select id="empresa" value={empresa} onChange={(e) => definirEmpresa(e.target.value)}>
              {Object.keys(cidadesPorEmpresa).sort().map((e) => <option key={e}>{e}</option>)}
            </select>
          </div>
          <div className="campo">
            <label htmlFor="cidade">Cidade</label>
            <select id="cidade" value={cidade} onChange={(e) => definirCidade(e.target.value)}>
              <option value="">Selecione…</option>
              {cidades.map((c) => <option key={c}>{c}</option>)}
            </select>
            {regiao && <div className="dica">Regional identificada: <strong>{regiao}</strong></div>}
          </div>
        </div>

        <div className="linha">
          <div className="campo">
            <label htmlFor="data">{perfil.rotuloData}</label>
            <input id="data" type="date" value={dataObra} onChange={(e) => definirDataObra(e.target.value)} />
          </div>
          {perfil.temHorario && (
            <div className="campo">
              <label htmlFor="horario">Horário (texto livre)</label>
              <input id="horario" value={horario} placeholder="ex.: 08:00 às 17:00"
                     onChange={(e) => definirHorario(e.target.value)} />
              {horarioLido && (
                <div className="dica">
                  Entendido como <strong>{horarioLido.usado}</strong>
                  {!horarioLido.horario_lido && ' (nada legível no texto; usando o padrão)'}
                </div>
              )}
            </div>
          )}
        </div>

        {perfil.temQtdPostes && (
          <div className="linha">
            <div className="campo">
              <label htmlFor="qtd">Quantidade de postes</label>
              <input id="qtd" type="number" min="1" value={qtdPostes} disabled={qtdNaoInformada}
                     onChange={(e) => definirQtdPostes(e.target.value)} />
            </div>
            <div className="campo" style={{ display: 'flex', alignItems: 'flex-end' }}>
              <label className="checkbox">
                <input type="checkbox" checked={qtdNaoInformada}
                       onChange={(e) => definirQtdNaoInformada(e.target.checked)} />
                Quantidade não informada
              </label>
            </div>
          </div>
        )}
      </div>

      <div className="cartao">
        <h2>📱 Detalhes do chamado</h2>
        {/* A origem decide só o assunto padrão: vindo do grupo de WhatsApp o
            texto é sempre o mesmo, então vale sugerir; vindo de e-mail o
            operador cola o assunto do próprio e-mail. */}
        {perfil.temOrigem && (
          <div className="campo">
            <label>Origem da Solicitação:</label>
            <div className="opcoes">
              <label className="checkbox">
                <input type="radio" name="origem" checked={origem === 'whatsapp'}
                       onChange={() => definirOrigem('whatsapp')} />
                💬 Grupo WhatsApp
              </label>
              <label className="checkbox">
                <input type="radio" name="origem" checked={origem === 'email'}
                       onChange={() => definirOrigem('email')} />
                📧 E-mail
              </label>
            </div>
          </div>
        )}

        <div className="campo">
          <label htmlFor="assunto">Assunto do Ticket:</label>
          <input id="assunto" value={assunto}
                 onChange={(e) => { definirAssunto(e.target.value); definirAssuntoTocado(true) }} />
        </div>
        <div className="campo">
          <label htmlFor="texto">Detalhes adicionais da solicitação:</label>
          <textarea id="texto" value={texto} placeholder="Digite aqui os detalhes adicionais..."
                    onChange={(e) => definirTexto(e.target.value)} />
        </div>
        <div className="campo">
          <label htmlFor="local">Link ou Geolocalização:</label>
          <input id="local" value={localizacao} placeholder="https://maps.google.com/?q=…"
                 onChange={(e) => definirLocalizacao(e.target.value)} />
        </div>

        <div className="campo">
          <label htmlFor="anexos">Anexos (imagens ou PDF)</label>
          {/* O botão nativo do `input type=file` traz o texto do NAVEGADOR — em
              português de Portugal vira "Escolher Ficheiros / Nenhum ficheiro
              selecionado", e não há como traduzir isso por HTML. A saída é
              esconder o input e usar o próprio `label` como botão: o clique no
              label abre o seletor igual, e o texto ao lado é nosso. */}
          <div className="upload">
            <input id="anexos" type="file" multiple accept=".png,.jpg,.jpeg,.pdf"
                   onChange={anexar} className="arquivo-oculto" />
            <label htmlFor="anexos" className="botao-upload">📎 Upload</label>
            <span className="dica">
              {arquivos.length === 0
                ? 'Nenhum arquivo selecionado'
                : `${arquivos.length} arquivo${arquivos.length > 1 ? 's' : ''} selecionado${arquivos.length > 1 ? 's' : ''}`}
            </span>
          </div>
          <div className="dica">
            Imagens aparecem no corpo do chamado; PDFs vão como anexo. O WhatsApp leva um anexo,
            com preferência para a imagem.
          </div>
          {enviandoAnexo && <div className="dica">Enviando…</div>}
          {arquivos.length > 0 && (
            <ul style={{ margin: '.5rem 0 0', paddingLeft: '1.1rem', fontSize: '.85rem' }}>
              {arquivos.map((a) => (
                <li key={a.id}>
                  {a.nome_original || a.nome} ({Math.round((a.tamanho || 0) / 1024)} KB){' '}
                  <button className="secundario" style={{ padding: '0 .35rem' }}
                          onClick={() => definirArquivos((l) => l.filter((x) => x.id !== a.id))}>
                    remover
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <label className="checkbox" style={{ marginBottom: '.9rem' }}>
          <input type="checkbox" checked={enviarWhats} onChange={(e) => definirEnviarWhats(e.target.checked)} />
          Avisar o supervisor por WhatsApp
        </label>

        {perfil.agendavel ? (
          <Agendamento
            agendar={agendar} definirAgendar={definirAgendar}
            dataObra={dataObra} horarioTexto={horario}
            horarioLido={horarioLido?.horario_lido || null}
            dataAg={dataAg} definirDataAg={definirDataAg}
            horaAg={horaAg} definirHoraAg={definirHoraAg}
          />
        ) : (
          <div className="dica" style={{ marginBottom: '.9rem' }}>
            O chamado de <strong>{perfil.rotulo}</strong> é criado <strong>agora</strong>,
            sem agendamento: a data acima é o prazo para responder, e adiar a
            abertura consumiria justamente esse prazo.
          </div>
        )}

        <button className="primario" onClick={enviar} disabled={salvando || enviandoAnexo}>
          {salvando ? 'Enviando…'
            : (agendar && perfil.agendavel) ? '🗓️ Agendar chamado' : '▶ Iniciar Automação'}
        </button>
      </div>
    </>
  )
}
