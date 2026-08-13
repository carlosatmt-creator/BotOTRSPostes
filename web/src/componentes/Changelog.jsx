import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { AlertCircle } from 'lucide-react'
import { Aviso, Cartao, Vazio } from '../ui.jsx'

/**
 * Renderiza o subconjunto de Markdown que o CHANGELOG usa, como elementos
 * React — nada de `innerHTML`.
 *
 * Escrito à mão em vez de trazer uma biblioteca: são cinco construções
 * (título, lista, negrito, código, link) e evita 40 KB no bundle mais uma
 * dependência para uma aba só. E, principalmente, gerar elementos em vez de
 * HTML cru tira a questão de XSS do caminho: mesmo que o arquivo mudasse,
 * não há como injetar marcação.
 */
function inline(texto, chave) {
  // Um regex só, alternando os três formatos, para preservar a ORDEM em que
  // aparecem. Processar um de cada vez embaralharia trechos aninhados.
  const partes = []
  const re = /\*\*(.+?)\*\*|`(.+?)`|\[(.+?)\]\((.+?)\)/g
  let ultimo = 0
  let m
  while ((m = re.exec(texto)) !== null) {
    if (m.index > ultimo) partes.push(texto.slice(ultimo, m.index))
    if (m[1] !== undefined) partes.push(<strong key={`${chave}-${m.index}`}>{m[1]}</strong>)
    else if (m[2] !== undefined) partes.push(<code key={`${chave}-${m.index}`}>{m[2]}</code>)
    else partes.push(
      <a key={`${chave}-${m.index}`} href={m[4]} target="_blank" rel="noreferrer">{m[3]}</a>,
    )
    ultimo = m.index + m[0].length
  }
  if (ultimo < texto.length) partes.push(texto.slice(ultimo))
  return partes
}

function renderizar(markdown) {
  const blocos = []
  let lista = null

  const fecharLista = () => {
    if (lista) { blocos.push(<ul key={`ul-${blocos.length}`}>{lista}</ul>); lista = null }
  }

  markdown.split('\n').forEach((linha, i) => {
    const cru = linha.trimEnd()
    const item = cru.match(/^(\s*)[-*]\s+(.*)$/)

    if (item) {
      if (!lista) lista = []
      // Indentação vira recuo, para as listas aninhadas do changelog não
      // ficarem todas no mesmo nível.
      const nivel = Math.floor(item[1].length / 2)
      lista.push(
        <li key={i} style={nivel ? { marginLeft: `${nivel * 1.1}rem` } : undefined}>
          {inline(item[2], i)}
        </li>,
      )
      return
    }
    fecharLista()

    if (!cru.trim()) return
    if (cru.startsWith('#### ')) blocos.push(<h4 key={i}>{inline(cru.slice(5), i)}</h4>)
    else if (cru.startsWith('### ')) blocos.push(<h3 key={i}>{inline(cru.slice(4), i)}</h3>)
    else if (cru.startsWith('## ')) blocos.push(<h2 key={i}>{inline(cru.slice(3), i)}</h2>)
    else if (cru.startsWith('# ')) blocos.push(<h2 key={i}>{inline(cru.slice(2), i)}</h2>)
    else if (cru.startsWith('> ')) blocos.push(
      <blockquote key={i}>{inline(cru.slice(2), i)}</blockquote>,
    )
    else blocos.push(<p key={i}>{inline(cru, i)}</p>)
  })
  fecharLista()
  return blocos
}

export default function Changelog() {
  const [texto, definirTexto] = useState(null)
  const [erro, definirErro] = useState(null)

  useEffect(() => {
    api.changelog()
      .then((r) => definirTexto(r.conteudo))
      .catch((e) => definirErro(e.message))
  }, [])

  if (erro) {
    return (
      <Aviso tom="erro" icone={AlertCircle}>Não consegui ler o changelog: {erro}</Aviso>
    )
  }
  if (texto === null) return <Vazio>Carregando…</Vazio>

  /* O markdown é convertido por `renderizar()` em elementos SEM classe — daí o
     estilo vir daqui, por seletor de descendente. Escrever classe em cada tag
     obrigaria a passar um mapa de estilos por toda a função de conversão. */
  return (
    <Cartao className="max-w-none
      [&_h2]:text-lg [&_h2]:font-bold [&_h2]:text-zinc-100 [&_h2]:mt-6 [&_h2]:mb-2
      [&_h2]:pb-2 [&_h2]:border-b [&_h2]:border-zinc-800 [&_h2:first-child]:mt-0
      [&_h3]:text-sm [&_h3]:font-semibold [&_h3]:text-indigo-400 [&_h3]:mt-4 [&_h3]:mb-1.5
      [&_h4]:text-sm [&_h4]:font-semibold [&_h4]:text-zinc-200 [&_h4]:mt-3
      [&_p]:text-sm [&_p]:text-zinc-300 [&_p]:leading-relaxed [&_p]:mb-2
      [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:space-y-1 [&_ul]:mb-3
      [&_li]:text-sm [&_li]:text-zinc-300 [&_li]:leading-relaxed
      [&_strong]:text-zinc-100 [&_strong]:font-semibold
      [&_code]:font-mono [&_code]:text-xs [&_code]:bg-zinc-950 [&_code]:border
      [&_code]:border-zinc-800 [&_code]:rounded [&_code]:px-1.5 [&_code]:py-0.5
      [&_code]:text-indigo-300
      [&_a]:text-indigo-400 [&_a]:underline [&_a]:underline-offset-2
      [&_blockquote]:border-l-2 [&_blockquote]:border-indigo-500/40
      [&_blockquote]:pl-3 [&_blockquote]:text-zinc-400 [&_blockquote]:italic">
      {renderizar(texto)}
    </Cartao>
  )
}
