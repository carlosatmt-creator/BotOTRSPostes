import { useState } from 'react'
import { auth } from '../sessao.js'
import { AlertCircle, Lock, LogIn, ShieldAlert } from 'lucide-react'
import { Aviso, Botao, CAMPO, CaixaDeMarcar, Cartao, Rotulo } from '../ui.jsx'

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
      <Cartao icone={ShieldAlert} titulo="Nenhum usuário cadastrado">
        <div className="space-y-3 text-sm text-zinc-400 leading-relaxed">
          <p>
            Crie o primeiro administrador no servidor, com este comando dentro da
            pasta do projeto:
          </p>
          <pre className="bg-zinc-950 border border-zinc-800 rounded-lg p-3 text-xs
                          text-zinc-300 font-mono overflow-x-auto whitespace-pre-wrap
                          break-words"><code>docker exec -it -w /app otrs_web python scripts/usuarios.py criar SEU_NOME --admin</code></pre>
          <p>Depois recarregue esta página.</p>
        </div>
      </Cartao>
    )
  }

  return (
    <Cartao icone={Lock} titulo="Entrar">
      <form onSubmit={enviar} className="space-y-4">
        {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}

        <div>
          <Rotulo htmlFor="login-usuario">Usuário</Rotulo>
          <input id="login-usuario" className={CAMPO} value={usuario}
                 autoComplete="username" autoFocus
                 onChange={(e) => definirUsuario(e.target.value)} />
        </div>
        <div>
          <Rotulo htmlFor="login-senha">Senha</Rotulo>
          <input id="login-senha" type="password" className={CAMPO} value={senha}
                 autoComplete="current-password"
                 onChange={(e) => definirSenha(e.target.value)} />
        </div>

        <CaixaDeMarcar id="login-lembrar" checked={lembrar}
                       onChange={(e) => definirLembrar(e.target.checked)}>
          Lembrar-me neste computador (7 dias)
        </CaixaDeMarcar>

        <Botao variante="primario" tamanho="lg" icone={LogIn} type="submit"
               className="w-full"
               disabled={entrando || !usuario.trim() || !senha}>
          {entrando ? 'Entrando…' : 'Entrar'}
        </Botao>
      </form>
    </Cartao>
  )
}
