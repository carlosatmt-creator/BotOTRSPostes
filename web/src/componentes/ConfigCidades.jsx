import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { AlertTriangle, Building2, Save } from 'lucide-react'

export default function ConfigCidades() {
  const [porEmpresa, definirPorEmpresa] = useState({})
  const [empresa, definirEmpresa] = useState('')
  const [linhas, definirLinhas] = useState([])
  const [erro, definirErro] = useState(null)
  const [ok, definirOk] = useState(null)
  const [avisos, definirAvisos] = useState([])
  const [salvando, definirSalvando] = useState(false)

  useEffect(() => {
    api.cidades().then((d) => {
      definirPorEmpresa(d)
      definirEmpresa(Object.keys(d).sort()[0] || '')
    }).catch((e) => definirErro(e.message))
  }, [])

  useEffect(() => {
    if (!empresa) return
    definirLinhas(Object.entries(porEmpresa[empresa] || {})
      .sort((a, b) => a[0].localeCompare(b[0], 'pt-BR'))
      .map(([cidade, regional]) => ({ cidade, regional })))
    definirOk(null); definirAvisos([])
  }, [empresa, porEmpresa])

  // Sugestões de regional: as que já estão em uso, nas duas empresas. A lista
  // fechada de verdade (FILA_ROT_POR_REGIONAL) vive no robô e não é exposta
  // pela API — quem valida é o servidor, que devolve aviso quando a regional
  // não tem fila ROT mapeada.
  const regionais = useMemo(() => [...new Set(
    Object.values(porEmpresa).flatMap((m) => Object.values(m)).filter(Boolean),
  )].sort((a, b) => a.localeCompare(b, 'pt-BR')), [porEmpresa])

  const mudar = (i, campo, valor) =>
    definirLinhas((l) => l.map((x, j) => (j === i ? { ...x, [campo]: valor } : x)))

  async function salvar() {
    definirErro(null); definirOk(null); definirAvisos([]); definirSalvando(true)
    const mapa = {}
    for (const { cidade, regional } of linhas) {
      const c = (cidade || '').trim()
      if (c) mapa[c] = (regional || '').trim()
    }
    try {
      const r = await api.gravarCidades(empresa, mapa)
      definirOk(`${r.cidades} cidade(s) salvas para ${empresa}.`)
      definirAvisos(r.avisos || [])
      // Recarrega do servidor: é a única forma de refletir o que ficou de fato
      // gravado, incluindo eventual normalização.
      definirPorEmpresa(await api.cidades())
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirSalvando(false)
    }
  }

  if (erro && !empresa) return <div className="aviso erro">{erro}</div>

  return (
    <>
      {erro && <div className="aviso erro">{erro}</div>}
      {ok && <div className="aviso ok">{ok}</div>}
      {avisos.map((a, i) => <div className="aviso info flex items-start gap-2" key={i}><AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />{a}</div>)}

      <div className="cartao">
        <h2 className="flex items-center gap-2"><Building2 className="w-4 h-4 text-indigo-400" aria-hidden="true" />Cidades por empresa</h2>
        <div className="dica" style={{ marginBottom: '.8rem' }}>
          Cada cidade precisa de uma <strong>regional</strong>, que decide para qual fila ROT o
          chamado filho vai. Regional sem fila mapeada faz a automação parar depois de criar o
          chamado pai — por isso o servidor avisa quando isso acontece.
        </div>

        <div className="campo">
          <label htmlFor="emp-cid">Empresa:</label>
          <select id="emp-cid" value={empresa} onChange={(e) => definirEmpresa(e.target.value)}>
            {Object.keys(porEmpresa).sort().map((e) => <option key={e}>{e}</option>)}
          </select>
        </div>

        <datalist id="regionais">
          {regionais.map((r) => <option key={r} value={r} />)}
        </datalist>

        <div className="rolagem">
          <table>
            <thead>
              <tr><th>Cidade</th><th>Regional</th><th style={{ width: '2rem' }} /></tr>
            </thead>
            <tbody>
              {linhas.map((linha, i) => (
                <tr key={i}>
                  <td>
                    <input value={linha.cidade} onChange={(e) => mudar(i, 'cidade', e.target.value)} />
                  </td>
                  <td>
                    <input list="regionais" value={linha.regional}
                           onChange={(e) => mudar(i, 'regional', e.target.value)} />
                  </td>
                  <td>
                    <button className="secundario perigo" title="Remover"
                            onClick={() => definirLinhas((l) => l.filter((_, j) => j !== i))}>×</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div style={{ marginTop: '.7rem', display: 'flex', gap: '.5rem' }}>
          <button className="secundario"
                  onClick={() => definirLinhas((l) => [...l, { cidade: '', regional: '' }])}>
            + Acrescentar cidade
          </button>
          <span className="dica" style={{ alignSelf: 'center' }}>
            {linhas.length} cidade(s) nesta empresa
          </span>
        </div>
      </div>

      <button className="primario" onClick={salvar} disabled={salvando}>
        {salvando ? 'Salvando…' : <><Save className="w-4 h-4" aria-hidden="true" />Salvar cidades</>}
      </button>
    </>
  )
}
