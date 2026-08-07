import { useState } from 'react'
import { auth } from '../sessao.js'

/**
 * Tela de entrada. É o que aparece antes de qualquer outra coisa.
 *
 * O "lembrar-me" não é conveniência de enfeite: quem opera isto entra todo dia,
 * e fricção diária é o que faz alguém desistir de uma proteção — ou pior,
 * deixar a senha anotada num papel ao lado do monitor.
 */
export default function Login({ aoEntrar, haUsuarios }) {
  const [usuario, definirUsuario] = useState('')
  const [senha, definirSenha] = useState('')
  const [lembrar, definirLembrar] = useState(true)
  const [erro, definirErro] = useState(null)
  const [entrando, definirEntrando] = useState(false)

  async function enviar(evento) {
    evento.preventDefault()
    definirErro(null)
    definirEntrando(true)
    try {
      aoEntrar(await auth.entrar(usuario.trim(), senha, lembrar))
    } catch (e) {
      definirErro(e.message)
      definirSenha('')
    } finally {
      definirEntrando(false)
    }
  }

  // Banco sem nenhum usuário: dizer o que fazer, em vez de deixar a pessoa
  // tentando entrar com uma conta que não existe. Cadastrar o primeiro admin
  // pela WEB seria uma janela de tomada de conta — o sistema está publicado na
  // internet, e quem chegasse primeiro viraria dono. Por isso, só pelo script.
  if (haUsuarios === false) {
    return (
      <div className="cartao">
        <h2>🔒 Nenhum usuário cadastrado</h2>
        <p className="dica">
          Crie o primeiro administrador no servidor, com este comando dentro da
          pasta do projeto:
        </p>
        <div className="progresso">
          <code>docker exec -it -w /app otrs_web python scripts/usuarios.py criar SEU_NOME --admin</code>
        </div>
        <p className="dica">Depois recarregue esta página.</p>
      </div>
    )
  }

  return (
    <div className="cartao cartao-login">
      <h2>🔐 Entrar</h2>
      {erro && <div className="aviso erro">{erro}</div>}

      <form onSubmit={enviar}>
        <div className="campo">
          <label htmlFor="login-usuario">Usuário:</label>
          <input id="login-usuario" value={usuario} autoComplete="username" autoFocus
                 onChange={(e) => definirUsuario(e.target.value)} />
        </div>
        <div className="campo">
          <label htmlFor="login-senha">Senha:</label>
          <input id="login-senha" type="password" value={senha} autoComplete="current-password"
                 onChange={(e) => definirSenha(e.target.value)} />
        </div>

        <label className="checkbox" style={{ marginBottom: '.9rem' }}>
          <input type="checkbox" checked={lembrar}
                 onChange={(e) => definirLembrar(e.target.checked)} />
          Lembrar-me neste computador (7 dias)
        </label>

        <button className="primario" type="submit"
                disabled={entrando || !usuario.trim() || !senha}>
          {entrando ? 'Entrando…' : '🔓 Entrar'}
        </button>
      </form>
    </div>
  )
}
