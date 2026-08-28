import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { AlertCircle } from 'lucide-react'
import { analisarMarkdown } from '../changelog-markdown.js'
import { Aviso, Cartao, Vazio } from '../ui.jsx'

/* Aqui só mora o mapeamento nó → elemento. Quem INTERPRETA o Markdown é
   `changelog-markdown.js`, que devolve dados e por isso tem teste em Node puro.
   O que sobrou neste arquivo é deliberadamente burro: nenhuma decisão de
   parsing pode voltar a se esconder dentro de um componente. */

const TAG_DO_TITULO = { 2: 'h2', 3: 'h3', 4: 'h4' }

/** Os trechos formatados de uma linha. Texto puro vai sem `key` — só elemento
    precisa de uma, e a posição no vetor é única e estável. */
function partesEmElementos(partes) {
  return partes.map((parte, i) => {
    if (parte.tipo === 'forte') return <strong key={i}>{parte.texto}</strong>
    if (parte.tipo === 'codigo') return <code key={i}>{parte.texto}</code>
    if (parte.tipo === 'link') {
      return (
        <a key={i} href={parte.href} target="_blank" rel="noreferrer">{parte.texto}</a>
      )
    }
    return parte.texto
  })
}

function blocoEmElemento(bloco, i) {
  if (bloco.tipo === 'lista') {
    return (
      <ul key={i}>
        {bloco.itens.map((item, j) => (
          // O recuo do aninhamento sai daqui: é medida, não classe fixa.
          <li key={j} style={item.nivel ? { marginLeft: `${item.nivel * 1.1}rem` } : undefined}>
            {partesEmElementos(item.partes)}
          </li>
        ))}
      </ul>
    )
  }
  if (bloco.tipo === 'titulo') {
    const Tag = TAG_DO_TITULO[bloco.nivel]
    return <Tag key={i}>{partesEmElementos(bloco.partes)}</Tag>
  }
  if (bloco.tipo === 'citacao') {
    return <blockquote key={i}>{partesEmElementos(bloco.partes)}</blockquote>
  }
  return <p key={i}>{partesEmElementos(bloco.partes)}</p>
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

  /* Os elementos nascem SEM classe — daí o estilo vir daqui, por seletor de
     descendente. Escrever classe em cada tag obrigaria a passar um mapa de
     estilos por toda a conversão. */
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
      {analisarMarkdown(texto).map(blocoEmElemento)}
    </Cartao>
  )
}
