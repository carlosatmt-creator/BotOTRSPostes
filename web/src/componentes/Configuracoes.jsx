import { useState } from 'react'
import { api, senhaPainel } from '../api.js'
import ConfigParametros from './ConfigParametros.jsx'
import ConfigCidades from './ConfigCidades.jsx'
import ConfigNotificacoes from './ConfigNotificacoes.jsx'

/**
 * Aba protegida pela senha do painel — a mesma do Streamlit.
 *
 * A senha vai em toda requisição de configuração, porque a API não tem sessão:
 * cada chamada se autentica sozinha. Fica em `sessionStorage`, então some ao
 * fechar a aba.
 *
 * O bloqueio de cinco tentativas é do servidor e **compartilhado** com o
 * Streamlit: errar aqui tranca lá também. É o comportamento certo, já que é a
 * mesma senha — mas vale saber antes de ficar tentando.
 */
export default function Configuracoes() {
  const [liberado, definirLiberado] = useState(false)
  const [senhaEmTextoPuro, definirSenhaEmTextoPuro] = useState(false)
  const [senha, definirSenha] = useState('')
  const [erro, definirErro] = useState(null)
  const [entrando, definirEntrando] = useState(false)
  const [sub, definirSub] = useState('parametros')

  async function entrar(evento) {
    evento?.preventDefault()
    definirErro(null); definirEntrando(true)
    try {
      const r = await api.verificarSenha(senha)
      senhaPainel.guardar(senha)
      definirSenhaEmTextoPuro(!!r.senha_em_texto_puro)
      definirLiberado(true)
      definirSenha('')
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirEntrando(false)
    }
  }

  function sair() {
    senhaPainel.esquecer()
    definirLiberado(false)
    definirSub('parametros')
  }

  if (!liberado) {
    return (
      <div className="cartao">
        <h2>🔒 Acesso restrito</h2>
        {erro && <div className="aviso erro">{erro}</div>}
        <form onSubmit={entrar}>
          <div className="campo">
            <label htmlFor="senha-painel">Senha de administrador:</label>
            <input id="senha-painel" type="password" value={senha} autoComplete="current-password"
                   onChange={(e) => definirSenha(e.target.value)} />
            <div className="dica">
              É a mesma senha do painel no Streamlit. Cinco erros bloqueiam o acesso por 15
              minutos, nas duas interfaces.
            </div>
          </div>
          <button className="primario" type="submit" disabled={entrando || !senha}>
            {entrando ? 'Verificando…' : '🔓 Entrar'}
          </button>
        </form>
      </div>
    )
  }

  return (
    <>
      <div className="cartao" style={{ display: 'flex', justifyContent: 'space-between',
                                       alignItems: 'center', gap: '.8rem' }}>
        <span>🔓 Acesso liberado</span>
        <button className="secundario" onClick={sair}>Sair das configurações</button>
      </div>

      <nav className="abas">
        <button className={sub === 'parametros' ? 'ativa' : ''}
                onClick={() => definirSub('parametros')}>🔧 Parâmetros do .env</button>
        <button className={sub === 'cidades' ? 'ativa' : ''}
                onClick={() => definirSub('cidades')}>🏙️ Cidades</button>
        <button className={sub === 'notificacoes' ? 'ativa' : ''}
                onClick={() => definirSub('notificacoes')}>📱 Notificações</button>
      </nav>

      {sub === 'parametros' && (
        <ConfigParametros senhaEmTextoPuro={senhaEmTextoPuro}
                          aoProteger={() => definirSenhaEmTextoPuro(false)} />
      )}
      {sub === 'cidades' && <ConfigCidades />}
      {sub === 'notificacoes' && <ConfigNotificacoes />}
    </>
  )
}
