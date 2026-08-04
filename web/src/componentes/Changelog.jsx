import { useEffect, useState } from 'react'
import { api } from '../api.js'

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

  if (erro) return <div className="aviso erro">Não consegui ler o changelog: {erro}</div>
  if (texto === null) return <div className="vazio">Carregando…</div>

  return <div className="cartao markdown">{renderizar(texto)}</div>
}
