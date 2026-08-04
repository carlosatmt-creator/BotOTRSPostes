import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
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

  return (
    <div className="pagina">
      <header>
        <h1>🔧 Solicitação de Postes</h1>
        <div className="versao">Automação OTRS — front React (experimental)</div>
        {saude && (
          <div className="saude">
            <span className={`bolinha ${saude.ok ? '' : 'ruim'}`} />
            {saude.ok
              ? <>sistema saudável · disco {saude.disco?.percentual}% · executor ativo</>
              : <>{saude.problemas?.join(' · ')}</>}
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

      {aba === 'formulario' && <Formulario aoMudarAgendamentos={atualizarCabecalho} />}
      {aba === 'agendados' && <Agendados aoMudar={atualizarCabecalho} />}
      {aba === 'historico' && <Historico />}
      {aba === 'config' && <Configuracoes />}
      {aba === 'changelog' && <Changelog />}

    </div>
  )
}
