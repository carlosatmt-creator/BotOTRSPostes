import { useEffect, useMemo, useState } from 'react'
import { api } from '../api.js'
import { cidadesRepetidas, comEmpresasDeDestino, montarMapaCidades } from '../cidades-dados.js'
import { ehFlowisp } from '../destinos.js'
import { AlertCircle, AlertTriangle, Building2, CheckCircle2, Plus, Save,
         X } from 'lucide-react'
import { Aviso, Botao, CABECALHO_TABELA, CAMPO, CORPO_TABELA, Cartao,
         LINHA_TABELA, Rotulo, TH } from '../ui.jsx'

export default function ConfigCidades() {
  const [porEmpresa, definirPorEmpresa] = useState({})
  const [empresa, definirEmpresa] = useState('')
  const [linhas, definirLinhas] = useState([])
  const [erro, definirErro] = useState(null)
  const [ok, definirOk] = useState(null)
  const [avisos, definirAvisos] = useState([])
  const [salvando, definirSalvando] = useState(false)

  // Os destinos só acrescentam a empresa que ainda não tem cidade (a Uai, na
  // v1.67.0). Se a rota falhar, a aba segue como antes.
  const [destinos, definirDestinos] = useState(null)

  useEffect(() => {
    Promise.all([api.cidades(), api.destinos().catch(() => null)]).then(([d, dest]) => {
      definirDestinos(dest)
      const completo = comEmpresasDeDestino(d, dest)
      definirPorEmpresa(completo)
      definirEmpresa(Object.keys(completo).sort()[0] || '')
    }).catch((e) => definirErro(e.message))
  }, [])

  // Só reconstrói as linhas. Limpar `ok`/`avisos` AQUI era o defeito: `salvar()`
  // grava, mostra a resposta e recarrega `porEmpresa` do servidor — o que
  // dispara este efeito e apagava, meio segundo depois, tanto o "salvo" quanto
  // os avisos que acabavam de chegar. E são justamente esses avisos que dizem
  // "regional sem fila ROT mapeada", a condição que faz a automação parar
  // depois de criar o chamado pai. Quem limpa agora é a troca de empresa.
  useEffect(() => {
    if (!empresa) return
    definirLinhas(Object.entries(porEmpresa[empresa] || {})
      .sort((a, b) => a[0].localeCompare(b[0], 'pt-BR'))
      .map(([cidade, regional]) => ({ cidade, regional })))
  }, [empresa, porEmpresa])

  const trocarEmpresa = (nova) => {
    definirEmpresa(nova)
    // A resposta do salvamento anterior falava da OUTRA empresa; mantê-la na
    // tela ao lado da nova lista faria parecer que vale para esta.
    definirOk(null); definirAvisos([]); definirErro(null)
  }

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
    // Cidade repetida com grafia IDÊNTICA some no objeto — a segunda linha
    // sobrescreve a primeira e leva junto a regional dela, que decide a fila
    // ROT do chamado filho. O servidor recusa repetição (`validar_mapa_cidades`),
    // mas nunca chega a ver esta: o JSON já sai com uma chave só. Por isso a
    // conferência é aqui — em `cidades-dados.js`, onde tem teste.
    const repetidas = cidadesRepetidas(linhas)
    if (repetidas.length) {
      definirOk(null); definirAvisos([])
      definirErro(`Cidade repetida: ${repetidas.join(', ')}. `
                  + 'Deixe uma linha por cidade — a de baixo apagaria a de cima.')
      return
    }

    definirErro(null); definirOk(null); definirAvisos([]); definirSalvando(true)
    const mapa = montarMapaCidades(linhas)
    try {
      const r = await api.gravarCidades(empresa, mapa)
      definirOk(`${r.cidades} cidade(s) salvas para ${empresa}.`)
      definirAvisos(r.avisos || [])
      // Recarrega do servidor: é a única forma de refletir o que ficou de fato
      // gravado, incluindo eventual normalização.
      definirPorEmpresa(comEmpresasDeDestino(await api.cidades(), destinos))
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirSalvando(false)
    }
  }

  if (erro && !empresa) return <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>

  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}
      {ok && <Aviso tom="ok" icone={CheckCircle2}>{ok}</Aviso>}
      {avisos.map((a, i) => (
        <Aviso tom="info" icone={AlertTriangle} key={i}>{a}</Aviso>
      ))}

      <Cartao icone={Building2} titulo="Cidades por empresa" className="space-y-4">
        {ehFlowisp(destinos, empresa) ? (
          // A Uai (v1.67.0) não passa pelo OTRS: a regional só aparece no texto
          // da tarefa. Repetir aqui a explicação da fila ROT ensinaria errado.
          <p className="text-xs text-zinc-500 leading-relaxed">
            A {empresa} recebe a tarefa no FlowISP, sem fila do OTRS: a{' '}
            <strong className="text-zinc-300">regional</strong> é obrigatória, mas só
            aparece no texto da tarefa.
          </p>
        ) : (
          <p className="text-xs text-zinc-500 leading-relaxed">
            Cada cidade precisa de uma <strong className="text-zinc-300">regional</strong>, que
            decide para qual fila ROT o chamado filho vai. Regional sem fila mapeada faz a
            automação parar depois de criar o chamado pai — por isso o servidor avisa quando
            isso acontece.
          </p>
        )}

        <div className="max-w-xs">
          <Rotulo htmlFor="emp-cid">Empresa</Rotulo>
          <select id="emp-cid" className={CAMPO} value={empresa}
                  onChange={(e) => trocarEmpresa(e.target.value)}>
            {Object.keys(porEmpresa).sort().map((e) => <option key={e}>{e}</option>)}
          </select>
        </div>

        <datalist id="regionais">
          {regionais.map((r) => <option key={r} value={r} />)}
        </datalist>

        <div className="border border-zinc-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className={CABECALHO_TABELA}>
                <tr>
                  <th className={TH}>Cidade</th>
                  <th className={TH}>Regional</th>
                  <th className={`${TH} w-10`}><span className="sr-only">Remover</span></th>
                </tr>
              </thead>
              <tbody className={CORPO_TABELA}>
                {linhas.map((linha, i) => (
                  <tr key={i} className={LINHA_TABELA}>
                    <td className="p-2">
                      <input className={CAMPO} value={linha.cidade}
                             aria-label={`Cidade da linha ${i + 1}`}
                             onChange={(e) => mudar(i, 'cidade', e.target.value)} />
                    </td>
                    <td className="p-2">
                      <input list="regionais" className={CAMPO} value={linha.regional}
                             aria-label={`Regional da linha ${i + 1}`}
                             onChange={(e) => mudar(i, 'regional', e.target.value)} />
                    </td>
                    <td className="p-2">
                      <button type="button"
                              onClick={() => definirLinhas((l) => l.filter((_, j) => j !== i))}
                              aria-label={`Remover ${linha.cidade || `linha ${i + 1}`}`}
                              className="p-1.5 rounded-lg text-zinc-500 hover:text-rose-400
                                         hover:bg-rose-500/10 transition-colors">
                        <X className="w-4 h-4" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="flex items-center gap-3 flex-wrap">
          <Botao variante="secundario" tamanho="sm" icone={Plus}
                 onClick={() => definirLinhas((l) => [...l, { cidade: '', regional: '' }])}>
            Acrescentar cidade
          </Botao>
          <span className="text-xs text-zinc-500 tabular-nums">
            {linhas.length} cidade(s) nesta empresa
          </span>
        </div>
      </Cartao>

      <div className="flex justify-end">
        <Botao variante="primario" tamanho="lg" icone={Save} onClick={salvar}
               disabled={salvando} className="w-full sm:w-auto">
          {salvando ? 'Salvando…' : 'Salvar cidades'}
        </Botao>
      </div>
    </>
  )
}
