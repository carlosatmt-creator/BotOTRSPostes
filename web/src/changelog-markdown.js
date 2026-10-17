// O parser do CHANGELOG.md — o subconjunto de Markdown que aquele arquivo usa,
// convertido em uma árvore de DADOS simples. Nada aqui conhece React.
//
// Por que devolve dados e não elementos: a suíte do front roda em Node puro,
// sem DOM. Enquanto o parser devolvia JSX, ele era a única coisa no front que
// interpreta o CHANGELOG e não tinha teste nenhum — e o arquivo de entrada
// acabou de mudar de forma na v1.50.2. `Changelog.jsx` ficou com o mapeamento
// nó → elemento, que é burro o bastante para não esconder regra.
//
// Escrito à mão em vez de trazer uma biblioteca: são cinco construções
// (título, lista, negrito, código, link) e evita 40 KB no bundle mais uma
// dependência para uma aba só. E, principalmente, gerar dados em vez de HTML
// cru tira a questão de XSS do caminho: mesmo que o arquivo mudasse, não há
// como injetar marcação — o componente cria elementos, nunca `innerHTML`.

/**
 * Quebra uma linha nos trechos formatados, PRESERVANDO A ORDEM em que
 * aparecem.
 *
 * Um regex só, alternando os três formatos, por isso mesmo: processar um de
 * cada vez (todos os negritos, depois todos os códigos) embaralharia trechos
 * aninhados e trocaria a ordem do texto.
 *
 * Devolve nós `{tipo}`: `texto`, `forte`, `codigo` e `link` (este com `href`).
 *
 * O regex nasce dentro da função. Hoje isso é barato, não necessário: o `while`
 * roda até `exec` devolver `null`, e é justamente aí que o próprio JavaScript
 * zera o `lastIndex` — içar o regex para o topo do módulo NÃO quebra nada,
 * comprovado por mutação. O que quebraria é a combinação disso com um `break`
 * ou `return` dentro do laço, que sairia com o `lastIndex` no meio da linha e
 * faria a chamada seguinte começar de lá. Mantê-lo local custa uma alocação
 * por linha e tira a pergunta do caminho.
 */
export function analisarInline(texto) {
  const partes = []
  const re = /\*\*(.+?)\*\*|`(.+?)`|\[(.+?)\]\((.+?)\)/g
  let ultimo = 0
  let m

  while ((m = re.exec(texto)) !== null) {
    if (m.index > ultimo) partes.push({ tipo: 'texto', texto: texto.slice(ultimo, m.index) })
    if (m[1] !== undefined) partes.push({ tipo: 'forte', texto: m[1] })
    else if (m[2] !== undefined) partes.push({ tipo: 'codigo', texto: m[2] })
    // Só http(s) vira link: um `[x](javascript:...)` executaria no clique. O
    // CHANGELOG é do repositório, mas a guarda custa uma linha.
    else if (/^https?:\/\//i.test(m[4])) partes.push({ tipo: 'link', texto: m[3], href: m[4] })
    else partes.push({ tipo: 'texto', texto: m[3] })
    ultimo = m.index + m[0].length
  }
  if (ultimo < texto.length) partes.push({ tipo: 'texto', texto: texto.slice(ultimo) })

  return partes
}

/**
 * O Markdown inteiro em blocos.
 *
 * Blocos possíveis: `titulo` (com `nivel`), `paragrafo`, `citacao` e `lista`
 * (com `itens`, cada um `{nivel, partes}`).
 *
 * `nivel` do título é o nível JÁ RENDERIZADO, não a contagem de `#`: o
 * CHANGELOG usa `#` uma vez só, no título do arquivo, e ele sai como `h2` como
 * todos os demais cabeçalhos de versão. Um `h1` dentro do painel competiria com
 * o cabeçalho da própria página.
 *
 * `nivel` do item de lista é o RECUO — a indentação dividida por 2 —, para as
 * listas aninhadas do changelog não ficarem todas rentes à margem.
 */
export function analisarMarkdown(markdown) {
  const blocos = []
  let lista = null

  const fecharLista = () => {
    if (lista) { blocos.push({ tipo: 'lista', itens: lista }); lista = null }
  }

  for (const linha of markdown.split('\n')) {
    const cru = linha.trimEnd()
    const item = cru.match(/^(\s*)[-*]\s+(.*)$/)

    if (item) {
      if (!lista) lista = []
      lista.push({ nivel: Math.floor(item[1].length / 2), partes: analisarInline(item[2]) })
      continue
    }
    fecharLista()

    if (!cru.trim()) continue
    // A ordem importa: `'## '` casaria também no começo de `'#### '`, então os
    // títulos mais fundos são testados primeiro.
    if (cru.startsWith('#### ')) blocos.push({ tipo: 'titulo', nivel: 4, partes: analisarInline(cru.slice(5)) })
    else if (cru.startsWith('### ')) blocos.push({ tipo: 'titulo', nivel: 3, partes: analisarInline(cru.slice(4)) })
    else if (cru.startsWith('## ')) blocos.push({ tipo: 'titulo', nivel: 2, partes: analisarInline(cru.slice(3)) })
    else if (cru.startsWith('# ')) blocos.push({ tipo: 'titulo', nivel: 2, partes: analisarInline(cru.slice(2)) })
    else if (cru.startsWith('> ')) blocos.push({ tipo: 'citacao', partes: analisarInline(cru.slice(2)) })
    else blocos.push({ tipo: 'paragrafo', partes: analisarInline(cru) })
  }
  fecharLista()

  return blocos
}
