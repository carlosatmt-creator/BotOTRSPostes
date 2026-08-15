import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api.js'
import { AlertCircle, Building2, CheckCircle2, ClipboardList, Info, Map,
         Plus, Save, Search, User } from 'lucide-react'
import { Aviso, Botao, BotaoRemover, CAMPO, CaixaDeMarcar, Cartao, DICA,
         LINHA_TABELA, Linha, MARCADOR, Rotulo, TD, TabelaEditavel,
         Vazio } from '../ui.jsx'

/**
 * Opção para um valor guardado que não está mais entre as escolhas.
 *
 * Sem ela a tela MENTE: apagar (ou renomear) um supervisor deixa
 * `por_regional`/`por_cidade` apontando para um nome que não é mais opção, e um
 * `<select>` cujo `value` não existe entre as `<option>` cai visualmente na
 * primeira — "— não notificar —". A regional parecia desatribuída, o estado
 * continuava com o nome antigo, e o salvamento ia embora com ele: a API então
 * recusa citando alguém que não aparece em lugar nenhum da tela. Vale igual
 * para a cidade de uma exceção que saiu do cadastro de cidades.
 */
function OpcaoOrfa({ valor, lista, motivo }) {
  if (!valor || lista.includes(valor)) return null
  return <option value={valor}>{valor} ({motivo})</option>
}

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
  const ultimaSimulacao = useRef('')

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
    // O erro da simulação anterior não vale mais: sem esta linha ele ficava no
    // topo da tela para sempre, acusando uma falha já superada.
    definirErro(null)
    // Duas trocas rápidas no seletor disparam duas requisições, e a primeira
    // pode voltar por último — o resultado exibido seria o da cidade errada.
    // Só a última pedida tem direito de escrever na tela.
    ultimaSimulacao.current = cidade
    if (!cidade) return
    try {
      const r = await api.simularNotificacao(cidade)
      if (ultimaSimulacao.current === cidade) definirSimulacao(r)
    } catch (e) {
      if (ultimaSimulacao.current === cidade) definirErro(e.message)
    }
  }

  const mudarRegional = (regional, supervisor) =>
    definirNotif((n) => ({ ...n, por_regional: { ...n.por_regional, [regional]: supervisor } }))
  const mudarCopia = (campo, valor) =>
    definirNotif((n) => ({ ...n, copia_fixa: { ...n.copia_fixa, [campo]: valor } }))

  if (erro && !notif) return <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>
  if (!notif) return <Vazio>Carregando…</Vazio>

  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}
      {ok && <Aviso tom="ok" icone={CheckCircle2}>{ok}</Aviso>}

      <Cartao>
        <CaixaDeMarcar id="enviar-supervisor" checked={!!notif.enviar_supervisor}
                       onChange={(e) => definirNotif((n) => ({ ...n, enviar_supervisor: e.target.checked }))}>
          Enviar notificação para o supervisor da regional/cidade
        </CaixaDeMarcar>
        <p className={DICA}>
          Desligado, só a cópia fixa recebe — que é o comportamento antigo.
        </p>
      </Cartao>

      <Cartao icone={User} titulo="Supervisores" className="space-y-4">
        <p className="text-xs text-zinc-500 leading-relaxed">
          O número precisa do código do país: <strong className="text-zinc-300">55</strong> +
          DDD + número (ex.: 5534912345678). Desmarcar <em>Ativo</em> suspende as
          notificações da pessoa sem perder as atribuições.
        </p>

        <TabelaEditavel colunas={['Supervisor', 'Número (55+DDD)', 'Ativo', '']}>
          {supervisores.map((s, i) => (
            <tr key={i} className={LINHA_TABELA}>
              <td className="p-2">
                <input className={CAMPO} value={s.nome} aria-label={`Nome do supervisor ${i + 1}`}
                       onChange={(e) => definirSupervisores(
                         (l) => l.map((x, j) => (j === i ? { ...x, nome: e.target.value } : x)))} />
              </td>
              <td className="p-2">
                <input className={CAMPO} value={s.numero} inputMode="numeric"
                       aria-label={`Número de ${s.nome || `supervisor ${i + 1}`}`}
                       onChange={(e) => definirSupervisores(
                         (l) => l.map((x, j) => (j === i ? { ...x, numero: e.target.value } : x)))} />
              </td>
              <td className="p-2 text-center">
                <input type="checkbox" className={MARCADOR} checked={s.ativo}
                       aria-label={`${s.nome || `Supervisor ${i + 1}`} ativo`}
                       onChange={(e) => definirSupervisores(
                         (l) => l.map((x, j) => (j === i ? { ...x, ativo: e.target.checked } : x)))} />
              </td>
              <td className="p-2">
                <BotaoRemover rotulo={s.nome || `supervisor ${i + 1}`}
                              onClick={() => definirSupervisores((l) => l.filter((_, j) => j !== i))} />
              </td>
            </tr>
          ))}
        </TabelaEditavel>

        <Botao variante="secundario" tamanho="sm" icone={Plus}
               onClick={() => definirSupervisores((l) => [...l, { nome: '', numero: '', ativo: true }])}>
          Acrescentar supervisor
        </Botao>
      </Cartao>

      {semCobertura.regionais.length > 0 && (
        <Aviso tom="info" icone={Info}>
          <strong className="font-semibold">
            {semCobertura.regionais.length} regional(is) sem supervisor
          </strong>: {semCobertura.regionais.join(', ')} — {semCobertura.cidades} cidade(s)
          cairiam só na cópia fixa. (Reflete o que está na tela; salve para valer.)
        </Aviso>
      )}

      <Cartao icone={Map} titulo="Supervisor de cada regional" className="space-y-4">
        <p className="text-xs text-zinc-500 leading-relaxed">
          Vale para todas as cidades da regional, exceto as listadas como exceção abaixo.
        </p>
        <TabelaEditavel colunas={['Regional', 'Supervisor']}>
          {regionais.map((r) => (
            <tr key={r} className={LINHA_TABELA}>
              <td className={`${TD} font-medium text-zinc-200`}>{r}</td>
              <td className="p-2">
                <select className={CAMPO} value={notif.por_regional?.[r] || ''}
                        aria-label={`Supervisor da regional ${r}`}
                        onChange={(e) => mudarRegional(r, e.target.value)}>
                  <option value="">— não notificar —</option>
                  {nomes.map((n) => <option key={n}>{n}</option>)}
                  <OpcaoOrfa valor={notif.por_regional?.[r] || ''} lista={nomes}
                             motivo="não está na lista de supervisores" />
                </select>
              </td>
            </tr>
          ))}
        </TabelaEditavel>
      </Cartao>

      <Cartao icone={Building2} titulo="Exceções por cidade" className="space-y-4">
        <p className="text-xs text-zinc-500 leading-relaxed">
          Para quando uma regional é dividida entre supervisores — é o caso de{' '}
          <strong className="text-zinc-300">Noroeste de Minas</strong>. O que estiver aqui
          tem prioridade sobre a regional.
        </p>
        <TabelaEditavel colunas={['Cidade', 'Supervisor', '']}>
          {excecoes.map((e, i) => (
            <tr key={i} className={LINHA_TABELA}>
              <td className="p-2">
                <select className={CAMPO} value={e.cidade} aria-label={`Cidade da exceção ${i + 1}`}
                        onChange={(ev) => definirExcecoes(
                          (l) => l.map((x, j) => (j === i ? { ...x, cidade: ev.target.value } : x)))}>
                  <option value="">Selecione…</option>
                  {cidades.map((c) => <option key={c}>{c}</option>)}
                  <OpcaoOrfa valor={e.cidade} lista={cidades}
                             motivo="não está mais no cadastro de cidades" />
                </select>
              </td>
              <td className="p-2">
                <select className={CAMPO} value={e.supervisor}
                        aria-label={`Supervisor da exceção ${i + 1}`}
                        onChange={(ev) => definirExcecoes(
                          (l) => l.map((x, j) => (j === i ? { ...x, supervisor: ev.target.value } : x)))}>
                  <option value="">Selecione…</option>
                  {nomes.map((n) => <option key={n}>{n}</option>)}
                  <OpcaoOrfa valor={e.supervisor} lista={nomes}
                             motivo="não está na lista de supervisores" />
                </select>
              </td>
              <td className="p-2">
                <BotaoRemover rotulo={e.cidade || `exceção ${i + 1}`}
                              onClick={() => definirExcecoes((l) => l.filter((_, j) => j !== i))} />
              </td>
            </tr>
          ))}
        </TabelaEditavel>
        <Botao variante="secundario" tamanho="sm" icone={Plus}
               onClick={() => definirExcecoes((l) => [...l, { cidade: '', supervisor: '' }])}>
          Acrescentar exceção
        </Botao>
      </Cartao>

      <Cartao icone={ClipboardList} titulo="Cópia fixa" className="space-y-4">
        <CaixaDeMarcar id="copia-ativa" checked={!!notif.copia_fixa?.ativo}
                       onChange={(e) => mudarCopia('ativo', e.target.checked)}>
          Enviar sempre também para:
        </CaixaDeMarcar>
        <Linha>
          <div>
            <Rotulo htmlFor="cf-nome">Nome</Rotulo>
            <input id="cf-nome" className={CAMPO} value={notif.copia_fixa?.nome || ''}
                   onChange={(e) => mudarCopia('nome', e.target.value)} />
          </div>
          <div>
            <Rotulo htmlFor="cf-num">Número (55+DDD)</Rotulo>
            <input id="cf-num" className={CAMPO} value={notif.copia_fixa?.numero || ''}
                   inputMode="numeric"
                   onChange={(e) => mudarCopia('numero', e.target.value)} />
          </div>
        </Linha>
        <p className={DICA}>
          É também o número que recebe os{' '}
          <strong className="text-zinc-300">alertas de disco cheio</strong> do executor.
        </p>
      </Cartao>

      <div className="flex justify-end">
        <Botao variante="primario" tamanho="lg" icone={Save} onClick={salvar}
               disabled={salvando} className="w-full sm:w-auto">
          {salvando ? 'Salvando…' : 'Salvar notificações'}
        </Botao>
      </div>

      <Cartao icone={Search} titulo="Quem receberia?" className="space-y-4">
        <p className="text-xs text-zinc-500 leading-relaxed">
          Confere a configuração <strong className="text-zinc-300">salva</strong> — salve
          antes para testar o que acabou de mudar.
        </p>
        <div className="max-w-sm">
          <select className={CAMPO} value={cidadeSim} aria-label="Simular para a cidade"
                  onChange={(e) => simular(e.target.value)}>
            <option value="">Simular para a cidade…</option>
            {cidades.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        {simulacao && (
          simulacao.destinos.length > 0 ? (
            <Aviso tom="ok" icone={CheckCircle2}>
              <strong className="font-semibold">{simulacao.cidade}</strong> (regional{' '}
              <em>{simulacao.regional}</em>) notificaria:{' '}
              {simulacao.destinos.map((d) => `${d.rotulo} (${d.numero})`).join(', ')}
            </Aviso>
          ) : (
            <Aviso tom="info" icone={Info}>
              <strong className="font-semibold">{simulacao.cidade}</strong> (regional{' '}
              <em>{simulacao.regional}</em>) não notificaria ninguém.
            </Aviso>
          )
        )}
      </Cartao>
    </>
  )
}
