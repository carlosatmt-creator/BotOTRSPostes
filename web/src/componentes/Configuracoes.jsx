import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { subAbaInicial, subAbasVisiveis } from '../sessao.js'
import ConfigParametros from './ConfigParametros.jsx'
import ConfigCidades from './ConfigCidades.jsx'
import ConfigNotificacoes from './ConfigNotificacoes.jsx'
import ConfigUsuarios from './ConfigUsuarios.jsx'
import { Sliders, Building2, Bell, Users } from 'lucide-react'

/**
 * Aba de configurações, recortada pelo PAPEL de quem entrou.
 *
 * Até a v1.42.0 esta tela pedia uma senha própria, digitada a cada sessão de
 * navegador, além de qualquer outra coisa — a API não tinha sessão, então cada
 * requisição se autenticava sozinha. Com login por papel isso saiu: quem
 * decide agora é o usuário autenticado, e o segundo segredo virou um token de
 * máquina que o `web_server.py` injeta.
 *
 * As sub-abas visíveis vêm de `sessao.js`, que é testado. Esconder aqui é só
 * cortesia: o servidor recusa `/api/config` para quem não é admin de qualquer
 * jeito, e é ele que protege.
 */
const ICONE_DA_SUB = {
  parametros: Sliders,
  cidades: Building2,
  notificacoes: Bell,
  usuarios: Users,
}

export default function Configuracoes({ sessao }) {
  const [sub, definirSub] = useState(() => subAbaInicial(sessao))
  const [senhaEmTextoPuro, definirSenhaEmTextoPuro] = useState(false)

  const abas = subAbasVisiveis(sessao)

  // Um papel que mudou (ou sessão que caiu) pode deixar `sub` apontando para
  // uma aba que não existe mais nesta lista — a tela ficaria em branco sem
  // nenhum aviso. Cair na primeira válida é o que evita isso.
  const atual = abas.some((a) => a.id === sub) ? sub : abas[0]?.id

  // Só o admin chega às rotas de `/config`, então só ele pode descobrir se a
  // senha do painel ainda está em texto puro no `.env`.
  //
  // Dentro de um efeito, e não no corpo do componente: ali a chamada rodaria a
  // CADA render, e como a resposta muda o estado, o render seguinte chamaria de
  // novo — um laço de requisições que só para quando alguém fecha a aba.
  const ehAdministrador = sessao?.papel === 'admin'
  useEffect(() => {
    if (!ehAdministrador) return
    api.lerConfig()
      .then((c) => definirSenhaEmTextoPuro(!!c?.senha_em_texto_puro))
      .catch(() => { /* a própria aba mostra o erro quando for aberta */ })
  }, [ehAdministrador])

  return (
    <>
      {/* Sub-navegação em "pílulas", e não com sublinhado como as abas de cima:
          duas fileiras de abas iguais empilhadas confundem qual delas está
          governando o conteúdo. */}
      <nav className="flex flex-wrap gap-2 pb-1" aria-label="Configurações">
        {abas.map((a) => {
          const Icone = ICONE_DA_SUB[a.id]
          const ativa = atual === a.id
          return (
            <button key={a.id} onClick={() => definirSub(a.id)}
                    aria-current={ativa ? 'page' : undefined}
                    className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs
                                font-medium border transition-colors ${ativa
                        ? 'bg-indigo-500/10 text-indigo-400 border-indigo-500/30'
                        : 'text-zinc-400 border-transparent hover:text-zinc-200 hover:bg-zinc-800/60'}`}>
              {Icone && <Icone className="w-3.5 h-3.5" aria-hidden="true" />}
              {a.rotulo}
            </button>
          )
        })}
      </nav>

      {atual === 'parametros' && (
        <ConfigParametros senhaEmTextoPuro={senhaEmTextoPuro}
                          aoProteger={() => definirSenhaEmTextoPuro(false)} />
      )}
      {atual === 'cidades' && <ConfigCidades />}
      {atual === 'notificacoes' && <ConfigNotificacoes />}
      {atual === 'usuarios' && <ConfigUsuarios eu={sessao} />}
    </>
  )
}
