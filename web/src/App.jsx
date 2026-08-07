import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import { VERSAO_BUNDLE, bundleDesatualizado } from './versao.js'
import Formulario from './componentes/Formulario.jsx'
import Agendados from './componentes/Agendados.jsx'
import Historico from './componentes/Historico.jsx'
import Configuracoes from './componentes/Configuracoes.jsx'
import Changelog from './componentes/Changelog.jsx'

export default function App() {
  const [aba, definirAba] = useState('formulario')
  const [saude, definirSaude] = useState(null)
  const [qtdAgendados, definirQtdAgendados] = useState(null)

  const atualizarCabecalho = useCallback(() => {
    // `/saude` responde 503 quando algo está errado, e o fetch NÃO rejeita
    // nesse caso — por isso lemos o corpo mesmo assim; ele traz `problemas`.
    api.saude()
      .then((s) => { definirSaude(s); definirQtdAgendados(s.agendamentos_abertos) })
      .catch(() => definirSaude({ ok: false, problemas: ['API fora do ar'] }))
  }, [])

  useEffect(() => {
    atualizarCabecalho()
    const t = setInterval(atualizarCabecalho, 30000)
    return () => clearInterval(t)
  }, [atualizarCabecalho])

  // Cada sinal usa o limiar que o SERVIDOR mandou — é o mesmo que decide o 503
  // em `/saude`. Sem o limiar no payload, a tela ficaria verde com o disco em
  // 95% até alguém lembrar de atualizar o número nos dois lugares.
  const disco = saude?.disco
  const discoOk = disco == null
    || disco.percentual < (disco.limite_percentual ?? 90)
  const executor = saude?.executor
  const executorOk = !!executor?.ultimo_sinal
    && (executor.ha_segundos ?? 0) <= (executor.limite_segundos ?? 420)
  const bundleVelho = bundleDesatualizado(VERSAO_BUNDLE, saude?.versao)

  return (
    <div className="pagina">
      <header>
        <h1>🔧 Solicitação de Postes</h1>
        {/* A versão vem de `/saude`, que é a versão da API rodando de verdade —
            não um número escrito no bundle, que ficaria para trás no dia em que
            só o back subisse. */}
        <div className="versao">
          Automação OTRS{saude?.versao ? ` v${saude.versao}` : ''}
        </div>
        {saude && (
          <div className="saude">
            {/* Um sinal por assunto: qual está vermelho já diz onde olhar, o
                que a linha única não dizia. Cada limiar é o do servidor (vem
                no próprio payload), nunca um número repetido aqui. */}
            <span className="sinal">
              <span className={`bolinha ${saude.ok ? '' : 'ruim'}`} />
              {saude.ok ? 'sistema saudável' : 'sistema com problema'}
            </span>
            <span className="sinal" title={saude.disco
              ? `${saude.disco.livre_gb} GB livres de ${saude.disco.total_gb} GB`
              : ''}>
              <span className={`bolinha ${discoOk ? '' : 'ruim'}`} />
              disco {saude.disco?.percentual ?? '—'}%
            </span>
            <span className="sinal" title={saude.executor?.ultimo_sinal
              ? `último sinal em ${new Date(saude.executor.ultimo_sinal).toLocaleString('pt-BR')}`
              : 'o executor nunca deu sinal de vida'}>
              <span className={`bolinha ${executorOk ? '' : 'ruim'}`} />
              executor {executorOk ? 'ativo' : 'parado'}
            </span>
          </div>
        )}
        {saude && !saude.ok && saude.problemas?.length > 0 && (
          <div className="saude problemas">{saude.problemas.join(' · ')}</div>
        )}
        {/* O deploy que esquece o `npm run build` era invisível: a versão no
            cabeçalho vem da API e continuava certa com o front velho na tela. */}
        {bundleVelho && (
          <div className="saude problemas">
            ⚠️ Esta página é a v{VERSAO_BUNDLE} e a API é a v{saude.versao} — o
            bundle do front não foi atualizado no último deploy. Recarregue; se
            persistir, falta enviar o <code>web/dist</code>.
          </div>
        )}
      </header>

      <nav className="abas">
        <button className={aba === 'formulario' ? 'ativa' : ''}
                onClick={() => definirAba('formulario')}>📝 Formulário</button>
        <button className={aba === 'agendados' ? 'ativa' : ''}
                onClick={() => definirAba('agendados')}>
          🗓️ Agendados{qtdAgendados ? ` (${qtdAgendados})` : ''}
        </button>
        <button className={aba === 'historico' ? 'ativa' : ''}
                onClick={() => definirAba('historico')}>📜 Histórico</button>
        <button className={aba === 'config' ? 'ativa' : ''}
                onClick={() => definirAba('config')}>⚙️ Configurações</button>
        <button className={aba === 'changelog' ? 'ativa' : ''}
                onClick={() => definirAba('changelog')}>🗒️ Changelog</button>
      </nav>

      {/* `<main>` não é enfeite semântico: é o ponto de referência que leitor de
          tela usa para pular direto ao conteúdo, sem reler cabeçalho e abas a
          cada troca. Era a segunda falha de acessibilidade apontada. */}
      <main>
        {aba === 'formulario' && <Formulario aoMudarAgendamentos={atualizarCabecalho} />}
        {aba === 'agendados' && <Agendados aoMudar={atualizarCabecalho} />}
        {aba === 'historico' && <Historico />}
        {aba === 'config' && <Configuracoes />}
        {aba === 'changelog' && <Changelog />}
      </main>
    </div>
  )
}
