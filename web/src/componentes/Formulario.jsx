import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import PainelExecucao from './PainelExecucao.jsx'

const hoje = () => new Date().toISOString().slice(0, 10)
const paraBR = (iso) => iso.split('-').reverse().join('/')

export default function Formulario({ aoMudarAgendamentos }) {
  const [cidadesPorEmpresa, definirCidades] = useState({})
  const [empresa, definirEmpresa] = useState('OnNet')
  const [cidade, definirCidade] = useState('')
  const [dataObra, definirDataObra] = useState(hoje())
  const [horario, definirHorario] = useState('')
  const [horarioLido, definirHorarioLido] = useState(null)
  const [qtdNaoInformada, definirQtdNaoInformada] = useState(false)
  const [qtdPostes, definirQtdPostes] = useState('1')
  const [assunto, definirAssunto] = useState('')
  const [assuntoTocado, definirAssuntoTocado] = useState(false)
  const [localizacao, definirLocalizacao] = useState('')
  const [texto, definirTexto] = useState('')
  const [enviarWhats, definirEnviarWhats] = useState(false)
  const [agendar, definirAgendar] = useState(false)
  const [executarEm, definirExecutarEm] = useState('')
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
    if (!assuntoTocado && cidade) {
      definirAssunto(`Troca de postes ${paraBR(dataObra)} - ${cidade}`)
    }
  }, [cidade, dataObra, assuntoTocado])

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
    definirQtdPostes('1'); definirQtdNaoInformada(false); definirExecutarEm('')
  }

  async function enviar() {
    const problemas = []
    if (!cidade) problemas.push('Escolha a cidade.')
    if (assunto.trim().length < 5) problemas.push('O assunto precisa de pelo menos 5 caracteres.')
    if (!localizacao.trim()) problemas.push('Localização é obrigatória.')
    if (agendar && !executarEm) problemas.push('Escolha quando o chamado deve ser criado.')
    if (problemas.length) { definirErros(problemas); definirSucesso(null); return }

    definirErros([]); definirSalvando(true)
    const dados = {
      empresa, cidade, data_obra: dataObra, assunto: assunto.trim(),
      localizacao: localizacao.trim(), horario, texto,
      qtd_postes: qtdNaoInformada ? 'Não informada' : String(qtdPostes),
      enviar_whatsapp: enviarWhats,
      anexos: arquivos.map((a) => a.id),
    }
    try {
      if (agendar) {
        const criado = await api.criarAgendamento({ ...dados, executar_em: new Date(executarEm).toISOString() })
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
            <label htmlFor="data">Data da troca de postes</label>
            <input id="data" type="date" value={dataObra} onChange={(e) => definirDataObra(e.target.value)} />
          </div>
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
        </div>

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
      </div>

      <div className="cartao">
        <h2>📱 Detalhes do chamado</h2>
        <div className="campo">
          <label htmlFor="assunto">Assunto</label>
          <input id="assunto" value={assunto}
                 onChange={(e) => { definirAssunto(e.target.value); definirAssuntoTocado(true) }} />
        </div>
        <div className="campo">
          <label htmlFor="local">Link ou geolocalização</label>
          <input id="local" value={localizacao} placeholder="https://maps.google.com/?q=…"
                 onChange={(e) => definirLocalizacao(e.target.value)} />
        </div>
        <div className="campo">
          <label htmlFor="texto">Detalhes adicionais</label>
          <textarea id="texto" value={texto} onChange={(e) => definirTexto(e.target.value)} />
        </div>

        <div className="campo">
          <label htmlFor="anexos">Anexos (imagens ou PDF)</label>
          <input id="anexos" type="file" multiple accept=".png,.jpg,.jpeg,.pdf" onChange={anexar} />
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

        <div className="campo">
          <label>Quando criar o chamado</label>
          <label className="checkbox">
            <input type="radio" checked={!agendar} onChange={() => definirAgendar(false)} />
            Criar agora (entra na fila)
          </label>
          <label className="checkbox" style={{ marginTop: '.3rem' }}>
            <input type="radio" checked={agendar} onChange={() => definirAgendar(true)} />
            Agendar
          </label>
          {agendar && (
            <input type="datetime-local" style={{ marginTop: '.5rem' }} value={executarEm}
                   onChange={(e) => definirExecutarEm(e.target.value)} />
          )}
        </div>

        <button className="primario" onClick={enviar} disabled={salvando || enviandoAnexo}>
          {salvando ? 'Enviando…' : agendar ? '🗓️ Agendar chamado' : '▶ Colocar na fila'}
        </button>
      </div>
    </>
  )
}
