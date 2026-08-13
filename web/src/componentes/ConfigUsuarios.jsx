import { useCallback, useEffect, useState } from 'react'
import { auth } from '../sessao.js'
import { AlertCircle, CheckCircle2, KeyRound, ShieldCheck, Trash2, User,
         UserPlus, Users } from 'lucide-react'
import { Aviso, Botao, CABECALHO_TABELA, CAMPO, CORPO_TABELA, Cartao, DICA,
         LINHA_TABELA, Linha, Rotulo, Selo, TD, TH, Vazio } from '../ui.jsx'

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

  if (carregando) return <Vazio>Carregando…</Vazio>

  return (
    <>
      {erro && <Aviso tom="erro" icone={AlertCircle}>{erro}</Aviso>}
      {aviso && <Aviso tom="ok" icone={CheckCircle2}>{aviso}</Aviso>}

      <Cartao icone={Users} titulo="Usuários">
        <div className="border border-zinc-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-zinc-300">
              <thead className={CABECALHO_TABELA}>
                <tr>
                  <th className={TH}>Usuário</th>
                  <th className={TH}>Papel</th>
                  <th className={TH}>Último acesso</th>
                  <th className={TH}><span className="sr-only">Ações</span></th>
                </tr>
              </thead>
              <tbody className={CORPO_TABELA}>
                {lista.map((u) => (
                  <tr key={u.id} className={LINHA_TABELA}>
                    <td className={`${TD} font-medium text-zinc-100`}>
                      <span className="flex items-center gap-2 flex-wrap">
                        {u.usuario}
                        {u.usuario === eu?.usuario && <Selo tom="info">você</Selo>}
                      </span>
                    </td>
                    <td className={TD}><Papel papel={u.papel} /></td>
                    <td className={`${TD} tabular-nums whitespace-nowrap text-zinc-400`}>
                      {u.ultimo_acesso
                        ? new Date(u.ultimo_acesso).toLocaleString('pt-BR')
                        : <span className="text-zinc-600">nunca entrou</span>}
                    </td>
                    <td className={TD}>
                      <div className="flex gap-2 flex-wrap justify-end">
                        <Botao variante="secundario" tamanho="sm" icone={KeyRound}
                               onClick={() => redefinir(u)}>Trocar senha</Botao>
                        <Botao variante="perigo" tamanho="sm" icone={Trash2}
                               onClick={() => excluir(u)}>Excluir</Botao>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </Cartao>

      <Cartao icone={UserPlus} titulo="Novo usuário">
        <form onSubmit={criar} className="space-y-4">
          <Linha>
            <div>
              <Rotulo htmlFor="novo-usuario">Usuário</Rotulo>
              <input id="novo-usuario" className={CAMPO} value={novoUsuario}
                     autoComplete="off"
                     onChange={(e) => definirNovoUsuario(e.target.value)} />
            </div>
            <div>
              <Rotulo htmlFor="novo-papel">Papel</Rotulo>
              <select id="novo-papel" className={CAMPO} value={novoPapel}
                      onChange={(e) => definirNovoPapel(e.target.value)}>
                <option value="operador">Usuário normal</option>
                <option value="admin">Administrador</option>
              </select>
            </div>
          </Linha>
          <div>
            <Rotulo htmlFor="nova-senha">Senha (mínimo 8 caracteres)</Rotulo>
            <input id="nova-senha" type="password" className={CAMPO} value={novaSenha}
                   autoComplete="new-password"
                   onChange={(e) => definirNovaSenha(e.target.value)} />
            <p className={DICA}>
              O usuário normal enxerga tudo, menos{' '}
              <strong className="text-zinc-300">Parâmetros do .env</strong> e esta aba
              de usuários.
            </p>
          </div>
          <div className="flex justify-end">
            <Botao variante="primario" tamanho="md" icone={UserPlus} type="submit"
                   disabled={!novoUsuario.trim() || novaSenha.length < 8}>
              Criar usuário
            </Botao>
          </div>
        </form>
      </Cartao>
    </>
  )
}
