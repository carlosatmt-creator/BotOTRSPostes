import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { ClipboardList, Map, Save, Search, User, Building2 } from 'lucide-react'

export default function ConfigNotificacoes() {
  const [notif, definirNotif] = useState(null)
  const [porEmpresa, definirPorEmpresa] = useState({})
  const [supervisores, definirSupervisores] = useState([])
  const [excecoes, definirExcecoes] = useState([])
  const [erro, definirErro] = useState(null)
  const [ok, definirOk] = useState(null)
  const [salvando, definirSalvando] = useState(false)
  const [cidadeSim, definirCidadeSim] = useState('')
  const [simulacao, definirSimulacao] = useState(null)

  useEffect(() => {
    Promise.all([api.lerNotificacoes(), api.cidades()])
      .then(([n, c]) => {
        definirNotif(n)
        definirPorEmpresa(c)
        definirSupervisores(Object.entries(n.supervisores || {})
          .map(([nome, d]) => ({ nome, numero: d.numero || '', ativo: d.ativo !== false })))
        definirExcecoes(Object.entries(n.por_cidade || {})
          .map(([cidade, sup]) => ({ cidade, supervisor: sup })))
      })
      .catch((e) => definirErro(e.message))
  }, [])

  const regionais = useMemo(() => [...new Set(
    Object.values(porEmpresa).flatMap((m) => Object.values(m)).filter(Boolean),
  )].sort((a, b) => a.localeCompare(b, 'pt-BR')), [porEmpresa])

  const cidades = useMemo(() => [...new Set(
    Object.values(porEmpresa).flatMap((m) => Object.keys(m)),
  )].sort((a, b) => a.localeCompare(b, 'pt-BR')), [porEmpresa])

  const nomes = supervisores.map((s) => s.nome.trim()).filter(Boolean)

  // Cobertura: regionais sem supervisor caem só na cópia fixa, em silêncio.
  // Só faz sentido avisar quando o envio a supervisor está LIGADO — desligado,
  // é o comportamento esperado, não uma lacuna.
  const semCobertura = useMemo(() => {
    if (!notif?.enviar_supervisor) return { regionais: [], cidades: 0 }
    const faltando = regionais.filter((r) => !(notif.por_regional || {})[r])
    const excecoes = new Set(Object.keys(notif.por_cidade || {}))
    const descobertas = Object.values(porEmpresa)
      .flatMap((m) => Object.entries(m))
      .filter(([cidade, reg]) => faltando.includes(reg) && !excecoes.has(cidade))
    return { regionais: faltando, cidades: new Set(descobertas.map(([c]) => c)).size }
  }, [notif, regionais, porEmpresa])

  function montar() {
    const mapaSup = {}
    for (const s of supervisores) {
      const nome = s.nome.trim()
      if (nome) mapaSup[nome] = { numero: s.numero.trim(), ativo: !!s.ativo }
    }
    const porCidade = {}
    for (const e of excecoes) {
      if (e.cidade && e.supervisor) porCidade[e.cidade] = e.supervisor
    }
    const porRegional = {}
    for (const [reg, sup] of Object.entries(notif.por_regional || {})) {
      if (sup) porRegional[reg] = sup
    }
    return {
      enviar_supervisor: !!notif.enviar_supervisor,
      supervisores: mapaSup,
      por_regional: porRegional,
      por_cidade: porCidade,
      copia_fixa: notif.copia_fixa || { ativo: false, nome: 'Cópia fixa', numero: '' },
    }
  }

  async function salvar() {
    definirErro(null); definirOk(null); definirSalvando(true)
    try {
      const r = await api.gravarNotificacoes(montar())
      definirOk(`Salvo: ${r.supervisores} supervisor(es), ${r.por_regional} regional(is) `
                + `e ${r.por_cidade} exceção(ões) por cidade.`)
    } catch (e) {
      // A API valida número, supervisor inexistente e cópia fixa sem número —
      // a mensagem dela é mais específica que qualquer coisa reescrita aqui.
      definirErro(e.message)
    } finally {
      definirSalvando(false)
    }
  }

  async function simular(cidade) {
    definirCidadeSim(cidade)
    definirSimulacao(null)
    if (!cidade) return
    try {
      definirSimulacao(await api.simularNotificacao(cidade))
    } catch (e) {
      definirErro(e.message)
    }
  }

  const mudarRegional = (regional, supervisor) =>
    definirNotif((n) => ({ ...n, por_regional: { ...n.por_regional, [regional]: supervisor } }))
  const mudarCopia = (campo, valor) =>
    definirNotif((n) => ({ ...n, copia_fixa: { ...n.copia_fixa, [campo]: valor } }))

  if (erro && !notif) return <div className="aviso erro">{erro}</div>
  if (!notif) return <div className="vazio">Carregando…</div>

  return (
    <>
      {erro && <div className="aviso erro">{erro}</div>}
      {ok && <div className="aviso ok">{ok}</div>}

      <div className="cartao">
        <label className="checkbox">
          <input type="checkbox" checked={!!notif.enviar_supervisor}
                 onChange={(e) => definirNotif((n) => ({ ...n, enviar_supervisor: e.target.checked }))} />
          Enviar notificação para o supervisor da regional/cidade
        </label>
        <div className="dica">
          Desligado, só a cópia fixa recebe — que é o comportamento antigo.
        </div>
      </div>

      <div className="cartao">
        <h2 className="flex items-center gap-2"><User className="w-4 h-4 text-indigo-400" aria-hidden="true" />Supervisores</h2>
        <div className="dica" style={{ marginBottom: '.6rem' }}>
          O número precisa do código do país: <strong>55</strong> + DDD + número
          (ex.: 5534912345678). Desmarcar <em>Ativo</em> suspende as notificações da pessoa
          sem perder as atribuições.
        </div>
        <div className="rolagem">
          <table>
            <thead>
              <tr><th>Supervisor</th><th>Número (55+DDD)</th><th>Ativo</th><th style={{ width: '2rem' }} /></tr>
            </thead>
            <tbody>
              {supervisores.map((s, i) => (
                <tr key={i}>
                  <td><input value={s.nome} onChange={(e) => definirSupervisores(
                    (l) => l.map((x, j) => (j === i ? { ...x, nome: e.target.value } : x)))} /></td>
                  <td><input value={s.numero} onChange={(e) => definirSupervisores(
                    (l) => l.map((x, j) => (j === i ? { ...x, numero: e.target.value } : x)))} /></td>
                  <td style={{ textAlign: 'center' }}>
                    <input type="checkbox" checked={s.ativo} onChange={(e) => definirSupervisores(
                      (l) => l.map((x, j) => (j === i ? { ...x, ativo: e.target.checked } : x)))} />
                  </td>
                  <td>
                    <button className="secundario perigo"
                            onClick={() => definirSupervisores((l) => l.filter((_, j) => j !== i))}>×</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button className="secundario" style={{ marginTop: '.6rem' }}
                onClick={() => definirSupervisores((l) => [...l, { nome: '', numero: '', ativo: true }])}>
          + Acrescentar supervisor
        </button>
      </div>

      {semCobertura.regionais.length > 0 && (
        <div className="aviso info">
          ℹ️ <strong>{semCobertura.regionais.length} regional(is) sem supervisor</strong>:{' '}
          {semCobertura.regionais.join(', ')} — {semCobertura.cidades} cidade(s) cairiam só na
          cópia fixa. (Reflete o que está na tela; salve para valer.)
        </div>
      )}

      <div className="cartao">
        <h2 className="flex items-center gap-2"><Map className="w-4 h-4 text-indigo-400" aria-hidden="true" />Supervisor de cada regional</h2>
        <div className="dica" style={{ marginBottom: '.6rem' }}>
          Vale para todas as cidades da regional, exceto as listadas como exceção abaixo.
        </div>
        <div className="rolagem">
          <table>
            <thead><tr><th>Regional</th><th>Supervisor</th></tr></thead>
            <tbody>
              {regionais.map((r) => (
                <tr key={r}>
                  <td>{r}</td>
                  <td>
                    <select value={notif.por_regional?.[r] || ''}
                            onChange={(e) => mudarRegional(r, e.target.value)}>
                      <option value="">— não notificar —</option>
                      {nomes.map((n) => <option key={n}>{n}</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="cartao">
        <h2 className="flex items-center gap-2"><Building2 className="w-4 h-4 text-indigo-400" aria-hidden="true" />Exceções por cidade</h2>
        <div className="dica" style={{ marginBottom: '.6rem' }}>
          Para quando uma regional é dividida entre supervisores — é o caso de
          <strong> Noroeste de Minas</strong>. O que estiver aqui tem prioridade sobre a regional.
        </div>
        <div className="rolagem">
          <table>
            <thead><tr><th>Cidade</th><th>Supervisor</th><th style={{ width: '2rem' }} /></tr></thead>
            <tbody>
              {excecoes.map((e, i) => (
                <tr key={i}>
                  <td>
                    <select value={e.cidade} onChange={(ev) => definirExcecoes(
                      (l) => l.map((x, j) => (j === i ? { ...x, cidade: ev.target.value } : x)))}>
                      <option value="">Selecione…</option>
                      {cidades.map((c) => <option key={c}>{c}</option>)}
                    </select>
                  </td>
                  <td>
                    <select value={e.supervisor} onChange={(ev) => definirExcecoes(
                      (l) => l.map((x, j) => (j === i ? { ...x, supervisor: ev.target.value } : x)))}>
                      <option value="">Selecione…</option>
                      {nomes.map((n) => <option key={n}>{n}</option>)}
                    </select>
                  </td>
                  <td>
                    <button className="secundario perigo"
                            onClick={() => definirExcecoes((l) => l.filter((_, j) => j !== i))}>×</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button className="secundario" style={{ marginTop: '.6rem' }}
                onClick={() => definirExcecoes((l) => [...l, { cidade: '', supervisor: '' }])}>
          + Acrescentar exceção
        </button>
      </div>

      <div className="cartao">
        <h2 className="flex items-center gap-2"><ClipboardList className="w-4 h-4 text-indigo-400" aria-hidden="true" />Cópia fixa</h2>
        <label className="checkbox">
          <input type="checkbox" checked={!!notif.copia_fixa?.ativo}
                 onChange={(e) => mudarCopia('ativo', e.target.checked)} />
          Enviar sempre também para:
        </label>
        <div className="linha" style={{ marginTop: '.6rem' }}>
          <div className="campo">
            <label htmlFor="cf-nome">Nome:</label>
            <input id="cf-nome" value={notif.copia_fixa?.nome || ''}
                   onChange={(e) => mudarCopia('nome', e.target.value)} />
          </div>
          <div className="campo">
            <label htmlFor="cf-num">Número (55+DDD):</label>
            <input id="cf-num" value={notif.copia_fixa?.numero || ''}
                   onChange={(e) => mudarCopia('numero', e.target.value)} />
          </div>
        </div>
        <div className="dica">
          É também o número que recebe os <strong>alertas de disco cheio</strong> do executor.
        </div>
      </div>

      <button className="primario" onClick={salvar} disabled={salvando}>
        {salvando ? 'Salvando…' : <><Save className="w-4 h-4" aria-hidden="true" />Salvar notificações</>}
      </button>

      <div className="cartao" style={{ marginTop: '1rem' }}>
        <h2 className="flex items-center gap-2"><Search className="w-4 h-4 text-indigo-400" aria-hidden="true" />Quem receberia?</h2>
        <div className="dica" style={{ marginBottom: '.6rem' }}>
          Confere a configuração <strong>salva</strong> — salve antes para testar o que acabou de mudar.
        </div>
        <div className="campo">
          <select value={cidadeSim} onChange={(e) => simular(e.target.value)}>
            <option value="">Simular para a cidade…</option>
            {cidades.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        {simulacao && (
          simulacao.destinos.length > 0 ? (
            <div className="aviso ok">
              <strong>{simulacao.cidade}</strong> (regional <em>{simulacao.regional}</em>) notificaria:{' '}
              {simulacao.destinos.map((d) => `${d.rotulo} (${d.numero})`).join(', ')}
            </div>
          ) : (
            <div className="aviso info">
              <strong>{simulacao.cidade}</strong> (regional <em>{simulacao.regional}</em>) não
              notificaria ninguém.
            </div>
          )
        )}
      </div>
    </>
  )
}
