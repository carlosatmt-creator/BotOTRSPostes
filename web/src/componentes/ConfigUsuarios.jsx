import { useCallback, useEffect, useState } from 'react'
import { auth } from '../sessao.js'
import { KeyRound, ShieldCheck, Trash2, User, UserPlus, Users } from 'lucide-react'

// Papel com ÍCONE: o administrador precisa saltar da lista, porque é a
// conta que alcança o `.env` e a gestão de usuários.
function Papel({ papel }) {
  const admin = papel === 'admin'
  const Icone = admin ? ShieldCheck : User
  return (
    <span className={`inline-flex items-center gap-1.5 ${admin
      ? 'text-indigo-400 font-medium' : 'text-zinc-400'}`}>
      <Icone className="w-3.5 h-3.5" aria-hidden="true" />
      {admin ? 'Administrador' : 'Usuário normal'}
    </span>
  )
}

/**
 * Gestão de usuários — só o administrador chega aqui.
 *
 * A tela esconde; quem recusa de verdade é o `web_server.py`. As duas camadas
 * existem por razões diferentes: o servidor protege, a tela evita que alguém
 * clique num botão que vai levar 403 sem explicação.
 */
export default function ConfigUsuarios({ eu }) {
  const [lista, definirLista] = useState([])
  const [carregando, definirCarregando] = useState(true)
  const [erro, definirErro] = useState(null)
  const [aviso, definirAviso] = useState(null)

  const [novoUsuario, definirNovoUsuario] = useState('')
  const [novaSenha, definirNovaSenha] = useState('')
  const [novoPapel, definirNovoPapel] = useState('operador')

  const carregar = useCallback(async () => {
    try {
      definirLista(await auth.usuarios())
      definirErro(null)
    } catch (e) {
      definirErro(e.message)
    } finally {
      definirCarregando(false)
    }
  }, [])

  useEffect(() => { carregar() }, [carregar])

  async function criar(evento) {
    evento.preventDefault()
    definirErro(null); definirAviso(null)
    try {
      await auth.criarUsuario(novoUsuario.trim(), novaSenha, novoPapel)
      definirNovoUsuario(''); definirNovaSenha(''); definirNovoPapel('operador')
      definirAviso(`Usuário '${novoUsuario.trim()}' criado.`)
      await carregar()
    } catch (e) {
      definirErro(e.message)
    }
  }

  async function excluir(u) {
    // Exclusão apaga as sessões da pessoa na hora — vale confirmar, porque
    // quem estiver usando o sistema naquele momento cai imediatamente.
    if (!window.confirm(`Excluir '${u.usuario}'? Ele será desconectado na hora.`)) return
    definirErro(null); definirAviso(null)
    try {
      await auth.excluirUsuario(u.id)
      definirAviso(`Usuário '${u.usuario}' excluído.`)
      await carregar()
    } catch (e) {
      // A API explica quando é regra do sistema ("é o único administrador").
      // Mostrar o texto dela é melhor que traduzir.
      definirErro(e.message)
    }
  }

  async function redefinir(u) {
    const senha = window.prompt(`Nova senha para '${u.usuario}' (mínimo 8 caracteres):`)
    if (!senha) return
    definirErro(null); definirAviso(null)
    try {
      await auth.redefinirSenha(u.id, senha)
      definirAviso(`Senha de '${u.usuario}' trocada. As sessões dele foram encerradas.`)
    } catch (e) {
      definirErro(e.message)
    }
  }

  if (carregando) return <div className="vazio">Carregando…</div>

  return (
    <>
      {erro && <div className="aviso erro">{erro}</div>}
      {aviso && <div className="aviso ok">{aviso}</div>}

      <div className="cartao">
        <h2 className="flex items-center gap-2"><Users className="w-4 h-4 text-indigo-400" aria-hidden="true" />Usuários</h2>
        <div className="rolagem">
          <table>
            <thead>
              <tr>
                <th>Usuário</th><th>Papel</th><th>Último acesso</th><th></th>
              </tr>
            </thead>
            <tbody>
              {lista.map((u) => (
                <tr key={u.id}>
                  <td>
                    {u.usuario}
                    {u.usuario === eu?.usuario && <span className="selo"> você</span>}
                  </td>
                  <td><Papel papel={u.papel} /></td>
                  <td className="numero">
                    {u.ultimo_acesso
                      ? new Date(u.ultimo_acesso).toLocaleString('pt-BR')
                      : 'nunca entrou'}
                  </td>
                  <td>
                    <div className="acoes">
                      <button className="secundario" onClick={() => redefinir(u)}>
                        <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />Trocar senha
                      </button>
                      <button className="secundario perigo" onClick={() => excluir(u)}>
                        <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />Excluir
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="cartao">
        <h2 className="flex items-center gap-2"><UserPlus className="w-4 h-4 text-indigo-400" aria-hidden="true" />Novo usuário</h2>
        <form onSubmit={criar}>
          <div className="linha">
            <div className="campo">
              <label htmlFor="novo-usuario">Usuário:</label>
              <input id="novo-usuario" value={novoUsuario} autoComplete="off"
                     onChange={(e) => definirNovoUsuario(e.target.value)} />
            </div>
            <div className="campo">
              <label htmlFor="novo-papel">Papel:</label>
              <select id="novo-papel" value={novoPapel}
                      onChange={(e) => definirNovoPapel(e.target.value)}>
                <option value="operador">Usuário normal</option>
                <option value="admin">Administrador</option>
              </select>
            </div>
          </div>
          <div className="campo">
            <label htmlFor="nova-senha">Senha (mínimo 8 caracteres):</label>
            <input id="nova-senha" type="password" value={novaSenha} autoComplete="new-password"
                   onChange={(e) => definirNovaSenha(e.target.value)} />
            <div className="dica">
              O usuário normal enxerga tudo, menos <strong>Parâmetros do .env</strong> e
              esta aba de usuários.
            </div>
          </div>
          <button className="primario" type="submit"
                  disabled={!novoUsuario.trim() || novaSenha.length < 8}>
            Criar usuário
          </button>
        </form>
      </div>
    </>
  )
}
