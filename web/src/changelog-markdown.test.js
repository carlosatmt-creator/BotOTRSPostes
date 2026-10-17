// Testes do parser do CHANGELOG.
//
// Este era o único código do front que interpreta o CHANGELOG.md e não tinha
// teste nenhum — justamente enquanto o arquivo de entrada mudava de forma. Os
// casos abaixo saem do CHANGELOG.md real (linhas copiadas dele), não de
// Markdown inventado: o que precisa continuar funcionando é o que aquele
// arquivo escreve.
import { describe, expect, it } from 'vitest'

import { analisarInline, analisarMarkdown } from './changelog-markdown.js'

/** Só os tipos, para afirmar a ORDEM sem repetir o texto inteiro. */
const tipos = (partes) => partes.map((p) => p.tipo)

describe('analisarInline', () => {
  it('texto sem formatação vira um nó só', () => {
    expect(analisarInline('Nada para formatar aqui.')).toEqual([
      { tipo: 'texto', texto: 'Nada para formatar aqui.' },
    ])
  })

  it('linha vazia não gera nó nenhum', () => {
    expect(analisarInline('')).toEqual([])
  })

  it('preserva a ORDEM dos três formatos misturados na mesma linha', () => {
    // A razão de existir um regex único com alternância: processar um formato
    // de cada vez devolveria todos os negritos, depois todos os códigos, e o
    // texto sairia embaralhado.
    const partes = analisarInline('Veja **isto**, o `arquivo.py` e o [manual](https://ex.to/m).')

    expect(tipos(partes)).toEqual(['texto', 'forte', 'texto', 'codigo', 'texto', 'link', 'texto'])
    expect(partes[1]).toEqual({ tipo: 'forte', texto: 'isto' })
    expect(partes[3]).toEqual({ tipo: 'codigo', texto: 'arquivo.py' })
    expect(partes[5]).toEqual({ tipo: 'link', texto: 'manual', href: 'https://ex.to/m' })
    expect(partes.map((p) => p.texto).join('')).toBe('Veja isto, o arquivo.py e o manual.')
  })

  it('a mesma ordem valendo quando o código vem ANTES do negrito', () => {
    // Espelho do caso acima: se o parser processasse um formato de cada vez, um
    // dos dois testes passaria por acidente e o outro não.
    const partes = analisarInline('`core/robo.py` saiu de 3 testes para **100**')

    expect(tipos(partes)).toEqual(['codigo', 'texto', 'forte'])
  })

  it('link do cabeçalho do arquivo, com a URL inteira', () => {
    const partes = analisarInline('segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/)')

    expect(partes[1]).toEqual({
      tipo: 'link',
      texto: 'Keep a Changelog',
      href: 'https://keepachangelog.com/pt-BR/1.1.0/',
    })
  })

  it('dois negritos na mesma linha não colapsam num só', () => {
    // O `.+?` é preguiçoso de propósito; ganancioso engoliria o miolo entre eles.
    const partes = analisarInline('**um** no meio **dois**')

    expect(partes.map((p) => p.texto)).toEqual(['um', ' no meio ', 'dois'])
    expect(tipos(partes)).toEqual(['forte', 'texto', 'forte'])
  })

  it('marcador sem fechar fica texto puro', () => {
    expect(analisarInline('um ** sozinho não formata')).toEqual([
      { tipo: 'texto', texto: 'um ** sozinho não formata' },
    ])
  })

  it('não guarda estado entre chamadas', () => {
    // Este teste NÃO é a rede contra içar o regex `g` para o topo do módulo —
    // mutação provou que aquilo passa verde, porque o laço roda até `exec`
    // devolver `null` e o JavaScript zera o `lastIndex` sozinho aí. Fica como
    // afirmação de idempotência, que é o que ele de fato mede.
    const linha = 'o **executor** e o `robô`'
    const primeira = analisarInline(linha)
    const segunda = analisarInline(linha)

    expect(segunda).toEqual(primeira)
    expect(tipos(segunda)).toEqual(['texto', 'forte', 'texto', 'codigo'])
  })
})

describe('analisarMarkdown — blocos', () => {
  it('distingue os quatro níveis de título', () => {
    // A ordem dos testes no parser importa: `'## '` casa também no começo de
    // `'#### '`. Se os rasos forem testados primeiro, todo título vira h2.
    const blocos = analisarMarkdown('# Changelog\n## [1.50.2] — 2026-08-28\n### Corrigido\n#### Detalhe')

    expect(blocos.map((b) => b.nivel)).toEqual([2, 2, 3, 4])
    expect(blocos.map((b) => b.partes[0].texto)).toEqual(
      ['Changelog', '[1.50.2] — 2026-08-28', 'Corrigido', 'Detalhe'],
    )
    expect(blocos.every((b) => b.tipo === 'titulo')).toBe(true)
  })

  it('`#` e `##` saem no MESMO nível', () => {
    // O `#` aparece uma vez só, no título do arquivo, e sai como h2 igual aos
    // cabeçalhos de versão: um h1 dentro do painel competiria com o cabeçalho
    // da própria página.
    const [um, dois] = analisarMarkdown('# Changelog\n## [1.50.2]')

    expect(um.nivel).toBe(dois.nivel)
  })

  it('título precisa do espaço depois do #', () => {
    const [bloco] = analisarMarkdown('#semespaco')

    expect(bloco.tipo).toBe('paragrafo')
  })

  it('citação e parágrafo', () => {
    const blocos = analisarMarkdown('> Um aviso destacado.\nUm parágrafo comum.')

    expect(blocos.map((b) => b.tipo)).toEqual(['citacao', 'paragrafo'])
    expect(blocos[0].partes[0].texto).toBe('Um aviso destacado.')
  })

  it('linhas em branco não viram bloco', () => {
    expect(analisarMarkdown('\n\n   \n')).toEqual([])
  })

  it('espaço no fim da linha não impede o título', () => {
    const [bloco] = analisarMarkdown('### Corrigido   ')

    expect(bloco).toEqual({ tipo: 'titulo', nivel: 3, partes: [{ tipo: 'texto', texto: 'Corrigido' }] })
  })
})

describe('analisarMarkdown — listas', () => {
  it('agrupa itens seguidos numa lista só', () => {
    const blocos = analisarMarkdown('- primeiro\n- segundo\n- terceiro')

    expect(blocos).toHaveLength(1)
    expect(blocos[0].tipo).toBe('lista')
    expect(blocos[0].itens.map((i) => i.partes[0].texto)).toEqual(['primeiro', 'segundo', 'terceiro'])
  })

  it('aceita `*` como marcador', () => {
    const [bloco] = analisarMarkdown('* com asterisco')

    expect(bloco.tipo).toBe('lista')
    expect(bloco.itens[0].partes[0].texto).toBe('com asterisco')
  })

  it('o recuo do item vem da indentação, dois espaços por nível', () => {
    const [bloco] = analisarMarkdown('- raso\n  - um nível\n    - dois níveis\n- raso de novo')

    expect(bloco.itens.map((i) => i.nivel)).toEqual([0, 1, 2, 0])
  })

  it('formatação dentro do item é interpretada', () => {
    const [bloco] = analisarMarkdown('  - Coluna **"Avisado?"** no Histórico; `GET /notificacoes/enviadas`')

    expect(bloco.itens[0].nivel).toBe(1)
    expect(tipos(bloco.itens[0].partes)).toEqual(['texto', 'forte', 'texto', 'codigo'])
  })

  it('a lista fecha quando vem um título', () => {
    const blocos = analisarMarkdown('- um\n- dois\n### Adicionado\n- três')

    expect(blocos.map((b) => b.tipo)).toEqual(['lista', 'titulo', 'lista'])
    expect(blocos[0].itens).toHaveLength(2)
    expect(blocos[2].itens).toHaveLength(1)
  })

  it('a lista fecha quando vem um parágrafo', () => {
    const blocos = analisarMarkdown('- um\numa frase solta')

    expect(blocos.map((b) => b.tipo)).toEqual(['lista', 'paragrafo'])
  })

  it('hífen no meio do texto não abre lista', () => {
    const [bloco] = analisarMarkdown('roda de segunda-feira a sábado')

    expect(bloco.tipo).toBe('paragrafo')
  })

  it('hífen sem espaço depois não abre lista', () => {
    const [bloco] = analisarMarkdown('-semespaco')

    expect(bloco.tipo).toBe('paragrafo')
  })

  it('linha em branco SEPARA a lista em duas', () => {
    // Comportamento herdado, fixado aqui para não mudar sem querer: a lista é
    // fechada antes de a linha em branco ser descartada. Duas `<ul>` em vez de
    // uma — visualmente quase igual, mas é uma decisão, e agora está provada.
    const blocos = analisarMarkdown('- um\n\n- dois')

    expect(blocos.map((b) => b.tipo)).toEqual(['lista', 'lista'])
  })

  it('lista no fim do arquivo é fechada', () => {
    const blocos = analisarMarkdown('### Corrigido\n- último item')

    expect(blocos.map((b) => b.tipo)).toEqual(['titulo', 'lista'])
  })
})

describe('um trecho do CHANGELOG real', () => {
  const TRECHO = [
    '## [1.50.1] — 2026-08-28 — o número do chamado tem 16 dígitos, não 13',
    '',
    '### Corrigido',
    '- **`TAMANHO_NUMERO_CHAMADO` estava errado.** Os chamados têm **16** dígitos.',
    '',
    '### Notas técnicas',
    '- Há agora um teste fixado no texto real que o OTRS devolve.',
  ].join('\n')

  it('sai na estrutura que a tela desenha', () => {
    const blocos = analisarMarkdown(TRECHO)

    expect(blocos.map((b) => b.tipo)).toEqual(['titulo', 'titulo', 'lista', 'titulo', 'lista'])
    expect(blocos.map((b) => b.nivel)).toEqual([2, 3, undefined, 3, undefined])
  })

  it('negrito com código dentro sai como um negrito só', () => {
    // O regex vê `**` antes da crase, então a crase fica DENTRO do negrito e
    // não vira `<code>`. É como o arquivo é renderizado hoje.
    const blocos = analisarMarkdown(TRECHO)
    const primeiroItem = blocos[2].itens[0].partes

    expect(primeiroItem[0]).toEqual({
      tipo: 'forte',
      texto: '`TAMANHO_NUMERO_CHAMADO` estava errado.',
    })
    expect(tipos(primeiroItem)).toEqual(['forte', 'texto', 'forte', 'texto'])
  })
})

describe('links do changelog', () => {
  it('só http(s) vira link; o resto fica como texto', () => {
    expect(analisarInline('[x](javascript:void)')).toEqual([{ tipo: 'texto', texto: 'x' }])
    expect(analisarInline('[doc](https://exemplo.com)')).toEqual(
      [{ tipo: 'link', texto: 'doc', href: 'https://exemplo.com' }])
  })
})
