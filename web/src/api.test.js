// O cliente da API — o único caminho por onde o front fala com o servidor.
//
// Roda em Node puro, com `fetch` trocado por um espião: não há navegador, não
// há rede, e nenhum destes testes depende do backend estar de pé.
//
// O que se prova aqui é o que a tela PERDE quando algo destes regride, e quase
// tudo regride calado:
//
//   - sem `credentials: 'same-origin'` o cookie HttpOnly não viaja e toda
//     chamada volta 401 — a tela manda para o login sem explicação;
//   - sem o gatilho no 401 a sessão expirada vira "HTTP 401" solto na tela;
//   - sem o `detail` a tela diz "deu erro" no lugar de "a cidade não é dessa
//     empresa";
//   - e a fronteira: se um segredo do servidor aparecer aqui, ele vai para o
//     bundle e qualquer um com o devtools aberto o lê.
import { readdirSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  HORARIO_PADRAO,
  api,
  notificarPerdaDeSessao,
  registrarPerdaDeSessao,
} from './api.js'

// --------------------------------------------------------------------------
// Andaime: um `fetch` de mentira que registra o que foi pedido.
// --------------------------------------------------------------------------

/** Chamadas feitas ao `fetch` nesta rodada: `{ url, opcoes }`. */
let chamadas = []

/** Monta uma resposta com a cara mínima que o `pedir()` olha. */
function resposta({ status = 200, corpo = undefined, semJson = false } = {}) {
  return {
    status,
    ok: status >= 200 && status < 300,
    json: async () => {
      if (semJson) throw new SyntaxError('Unexpected token < in JSON')
      return corpo
    },
  }
}

/** Instala o `fetch` de mentira devolvendo sempre a mesma resposta. */
function stubFetch(resp = resposta({ corpo: {} })) {
  const fn = vi.fn(async (url, opcoes) => {
    chamadas.push({ url, opcoes })
    return typeof resp === 'function' ? resp(url, opcoes) : resp
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

/** A única chamada da rodada — falha alto se houve zero ou mais de uma. */
function unicaChamada() {
  expect(chamadas).toHaveLength(1)
  return chamadas[0]
}

beforeEach(() => {
  chamadas = []
  // O gatilho é estado de MÓDULO: sem zerar, um teste registraria o espião do
  // anterior e o seguinte "passaria" medindo o objeto errado.
  registrarPerdaDeSessao(() => {})
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  registrarPerdaDeSessao(() => {})
})

// --------------------------------------------------------------------------
// O cookie de sessão
// --------------------------------------------------------------------------

describe('credenciais', () => {
  it('toda chamada vai com credentials same-origin', async () => {
    // O cookie de sessão é HttpOnly: o JS nem o lê. Ele só acompanha a
    // requisição porque o fetch o inclui, e o padrão do fetch NÃO inclui.
    // Sem isto, o servidor não reconhece ninguém e devolve 401 em tudo — a
    // tela inteira vira "sua sessão expirou" logo depois do login certo.
    stubFetch(resposta({ corpo: { ok: true } }))

    await api.cidades()

    expect(unicaChamada().opcoes.credentials).toBe('same-origin')
  })

  it('a rota de saúde também vai com credentials', async () => {
    // `saude()` não passa por `pedir()` — tem o fetch dela. Já era um lugar
    // fácil de esquecer, e sem o cookie o painel de saúde ficaria mudo.
    stubFetch(resposta({ corpo: { versao: '1.0.0' } }))

    await api.saude()

    expect(unicaChamada().opcoes.credentials).toBe('same-origin')
  })

  it('o método da rota chega ao fetch junto com as credenciais', async () => {
    // Provado por mutação: tirar o `{ method: 'DELETE' }` do `cancelar()` faz
    // este teste cair. (Inverter a ordem do spread com o `credentials`, por
    // outro lado, NÃO muda nada hoje — nenhuma rota manda `credentials` —, e
    // este teste não afirma que muda.)
    stubFetch(resposta({ status: 204 }))

    await api.cancelar(7)

    expect(unicaChamada().opcoes.method).toBe('DELETE')
  })
})

// --------------------------------------------------------------------------
// 401: a sessão caída
// --------------------------------------------------------------------------

describe('sessão caída', () => {
  it('401 aciona o gatilho e diz o que fazer', async () => {
    const gatilho = vi.fn()
    registrarPerdaDeSessao(gatilho)
    stubFetch(resposta({ status: 401, corpo: { detail: 'Not authenticated' } }))

    // A mensagem é o texto que a pessoa lê. "HTTP 401" não diz que basta
    // entrar de novo — e sem o gatilho a tela nem volta para o login.
    await expect(api.cidades()).rejects.toThrow('Sua sessão expirou. Entre novamente.')
    expect(gatilho).toHaveBeenCalledTimes(1)
  })

  it('o 401 vence o `detail` do corpo', async () => {
    // A API manda `detail: "Not authenticated"` no 401. Deixar esse texto
    // chegar à tela seria trocar uma instrução acionável por jargão.
    registrarPerdaDeSessao(() => {})
    stubFetch(resposta({ status: 401, corpo: { detail: 'Not authenticated' } }))

    await expect(api.cidades()).rejects.toThrow(/sessão expirou/)
    await expect(api.cidades()).rejects.not.toThrow(/Not authenticated/)
  })

  it('403 NÃO é sessão caída', async () => {
    // 403 é "você está logado e não pode isto" (o operador batendo numa rota
    // de admin). Mandar essa pessoa para o login a faria entrar de novo com a
    // mesma conta e levar o mesmo 403 — laço sem saída.
    const gatilho = vi.fn()
    registrarPerdaDeSessao(gatilho)
    stubFetch(resposta({ status: 403, corpo: { detail: 'Somente administradores.' } }))

    await expect(api.lerConfig()).rejects.toThrow('Somente administradores.')
    expect(gatilho).not.toHaveBeenCalled()
  })

  it('notificarPerdaDeSessao lê o callback NA HORA da chamada', async () => {
    // `sessao.js` importa esta função no topo do módulo, muito antes de o
    // `App.jsx` registrar o dele. Se ela virar uma referência capturada
    // (`export const notificarPerdaDeSessao = aoPerderSessao`) ela guarda o
    // no-op inicial para sempre: o registro do App nunca é visto, e um 401 na
    // aba de Usuários deixa a tela presa até alguém recarregar na mão.
    const gatilho = vi.fn()
    registrarPerdaDeSessao(gatilho)

    notificarPerdaDeSessao()

    expect(gatilho).toHaveBeenCalledTimes(1)
  })

  it('o último registro é o que vale, e não há registro obrigatório', () => {
    const primeiro = vi.fn()
    const segundo = vi.fn()
    registrarPerdaDeSessao(primeiro)
    registrarPerdaDeSessao(segundo)

    notificarPerdaDeSessao()

    expect(primeiro).not.toHaveBeenCalled()
    expect(segundo).toHaveBeenCalledTimes(1)
    // E sem ninguém registrado não pode explodir: o `sessao.js` chama isto
    // mesmo antes de o App montar.
    registrarPerdaDeSessao(() => {})
    expect(() => notificarPerdaDeSessao()).not.toThrow()
  })
})

// --------------------------------------------------------------------------
// O motivo do erro
// --------------------------------------------------------------------------

describe('mensagem de erro', () => {
  it('mostra o `detail` da API em vez do código', async () => {
    // Este é o caso real: a API recusa a criação porque a cidade pertence a
    // outra empresa. "HTTP 400" mandaria a pessoa abrir um chamado de
    // suporte; o detail resolve na hora.
    stubFetch(resposta({
      status: 400,
      corpo: { detail: 'A cidade Patos de Minas não é da empresa CEMIG.' },
    }))

    await expect(api.criarExecucao({}))
      .rejects.toThrow('A cidade Patos de Minas não é da empresa CEMIG.')
  })

  it('serializa o `detail` quando ele não é texto', async () => {
    // O 422 do FastAPI manda uma LISTA de erros de validação. Sem o
    // JSON.stringify a tela mostrava "[object Object]" — pior que o código,
    // porque parece defeito da tela e não recusa do servidor.
    stubFetch(resposta({
      status: 422,
      corpo: { detail: [{ loc: ['body', 'cidade'], msg: 'field required' }] },
    }))

    const erro = await api.criarExecucao({}).catch((e) => e)

    expect(erro.message).toContain('field required')
    expect(erro.message).not.toContain('[object Object]')
  })

  it('resposta de erro sem JSON deixa o código HTTP', async () => {
    // 502 do proxy, 413 do nginx: vem HTML ou nada. Sem o try/catch, o erro
    // que chega à tela é o do parser ("Unexpected token <"), que esconde
    // completamente qual foi o problema.
    stubFetch(resposta({ status: 502, semJson: true }))

    await expect(api.cidades()).rejects.toThrow('HTTP 502')
  })

  it('corpo de erro sem `detail` também deixa o código', async () => {
    stubFetch(resposta({ status: 500, corpo: { erro: 'boom' } }))

    await expect(api.cidades()).rejects.toThrow('HTTP 500')
  })
})

// --------------------------------------------------------------------------
// Corpo da resposta
// --------------------------------------------------------------------------

describe('corpo da resposta', () => {
  it('200 devolve o JSON', async () => {
    stubFetch(resposta({ corpo: [{ nome: 'Patos de Minas' }] }))

    await expect(api.cidades()).resolves.toEqual([{ nome: 'Patos de Minas' }])
  })

  it('204 devolve null sem tentar ler corpo', async () => {
    // 204 é "feito, sem conteúdo" — é o que `cancelar()` recebe. Chamar
    // `.json()` num corpo vazio LEVANTA, e o cancelamento que deu certo
    // apareceria na tela como falha.
    const json = vi.fn(async () => { throw new SyntaxError('Unexpected end of JSON input') })
    stubFetch({ status: 204, ok: true, json })

    await expect(api.cancelar(7)).resolves.toBeNull()
    expect(json).not.toHaveBeenCalled()
  })
})

// --------------------------------------------------------------------------
// comJson
// --------------------------------------------------------------------------

describe('corpo em JSON', () => {
  it('manda método, Content-Type e o corpo serializado', async () => {
    stubFetch(resposta({ corpo: {} }))

    await api.criarExecucao({ cidade: 'Patos de Minas', postes: 3 })

    const { opcoes } = unicaChamada()
    expect(opcoes.method).toBe('POST')
    expect(opcoes.headers).toEqual({ 'Content-Type': 'application/json' })
    // Sem o `Content-Type`, o FastAPI recusa com 422 antes de olhar o corpo.
    expect(JSON.parse(opcoes.body)).toEqual({ cidade: 'Patos de Minas', postes: 3 })
  })

  it('PUT de remarcação leva o campo que a API espera', async () => {
    stubFetch(resposta({ corpo: {} }))

    await api.remarcar(42, '2026-09-01T07:00:00')

    const { url, opcoes } = unicaChamada()
    expect(url).toBe('/api/agendamentos/42')
    expect(opcoes.method).toBe('PUT')
    expect(JSON.parse(opcoes.body)).toEqual({ executar_em: '2026-09-01T07:00:00' })
  })

  it('reconhecimento manda chamado, quem e motivo — com motivo vazio por padrão', async () => {
    stubFetch(resposta({ corpo: {} }))

    await api.reconhecerSemAviso('2026000123456', 'chefe')

    const { url, opcoes } = unicaChamada()
    expect(url).toBe('/api/reconhecimentos')
    expect(JSON.parse(opcoes.body))
      .toEqual({ chamado: '2026000123456', quem: 'chefe', motivo: '' })
  })
})

// --------------------------------------------------------------------------
// As rotas
// --------------------------------------------------------------------------

describe('rotas', () => {
  /** Chama a rota e devolve a URL que o fetch recebeu. */
  async function urlDe(fn) {
    chamadas = []
    stubFetch(resposta({ corpo: {} }))
    await fn()
    return unicaChamada().url
  }

  it('tudo pendura em /api, e em caminho RELATIVO', async () => {
    // Relativo é o que mantém a chamada na mesma origem que serviu a página —
    // é o que dispensa CORS e é o que permite a API continuar escutando só em
    // 127.0.0.1. Uma URL absoluta aqui exporia a API à internet.
    const rotas = [
      () => api.cidades(),
      () => api.fila(),
      () => api.status(),
      () => api.changelog(),
      () => api.lerConfig(),
      () => api.lerNotificacoes(),
      () => api.saude(),
    ]
    for (const rota of rotas) {
      const url = await urlDe(rota)
      expect(url.startsWith('/api/')).toBe(true)
      expect(url).not.toMatch(/^[a-z]+:\/\//i)
    }
  })

  it('o histórico pede uma página nomeando limite e deslocamento', async () => {
    // `Historico.jsx` roda estes dois em laço até vir lote incompleto. Trocar
    // o nome de um parâmetro faz a API cair no padrão dela: o laço lê sempre
    // a MESMA primeira página e a aba trava carregando para sempre.
    expect(await urlDe(() => api.historico(200, 0)))
      .toBe('/api/historico?limite=200&deslocamento=0')
    expect(await urlDe(() => api.historico(50, 150)))
      .toBe('/api/historico?limite=50&deslocamento=150')
    // E os padrões, que é como `Historico.jsx` chama na primeira carga.
    expect(await urlDe(() => api.historico()))
      .toBe('/api/historico?limite=200&deslocamento=0')
  })

  it('a execução é buscada pelo id', async () => {
    expect(await urlDe(() => api.execucao('abc-123'))).toBe('/api/execucoes/abc-123')
  })

  it('agendamentos filtra por somente_abertos, com true por padrão', async () => {
    // O padrão é o que a aba de Agendados usa. Se ele virar `false`, a lista
    // passa a mostrar o que já foi executado misturado com o que falta.
    expect(await urlDe(() => api.agendamentos()))
      .toBe('/api/agendamentos?somente_abertos=true')
    expect(await urlDe(() => api.agendamentos(false)))
      .toBe('/api/agendamentos?somente_abertos=false')
  })

  it('executar agora é POST na sub-rota do agendamento', async () => {
    chamadas = []
    stubFetch(resposta({ corpo: {} }))
    await api.executarAgora(9)
    const { url, opcoes } = unicaChamada()
    expect(url).toBe('/api/agendamentos/9/executar')
    expect(opcoes.method).toBe('POST')
  })

  it('atualizar status é POST e não devolve nada útil', async () => {
    chamadas = []
    stubFetch(resposta({ status: 204 }))
    await api.atualizarStatus()
    const { url, opcoes } = unicaChamada()
    expect(url).toBe('/api/status/atualizar')
    expect(opcoes.method).toBe('POST')
  })

  it('notificações enviadas leva o limite, com 100 por padrão', async () => {
    expect(await urlDe(() => api.notificacoesEnviadas())).toBe('/api/notificacoes/enviadas?limite=100')
    expect(await urlDe(() => api.notificacoesEnviadas(5))).toBe('/api/notificacoes/enviadas?limite=5')
  })

  it('proteger senha é POST', async () => {
    chamadas = []
    stubFetch(resposta({ corpo: {} }))
    await api.protegerSenha()
    expect(unicaChamada().opcoes.method).toBe('POST')
  })
})

// --------------------------------------------------------------------------
// Escapes na querystring e no caminho
// --------------------------------------------------------------------------

describe('escape de texto livre na URL', () => {
  async function urlDe(fn) {
    chamadas = []
    stubFetch(resposta({ corpo: {} }))
    await fn()
    return unicaChamada().url
  }

  it('o texto do horário é escapado inteiro', async () => {
    // É texto livre colado pelo operador: `&`, `#` e `+` são comuns em
    // "amanhã 7h & 9h". Sem escape o `&` corta o parâmetro e a API lê metade
    // da frase — o horário sai errado sem ninguém perceber.
    expect(await urlDe(() => api.lerHorario('amanhã 7h & 9h')))
      .toBe('/api/horario/leitura?texto=amanh%C3%A3%207h%20%26%209h')
    expect(await urlDe(() => api.lerHorario('a+b#c')))
      .toBe('/api/horario/leitura?texto=a%2Bb%23c')
  })

  it('a cidade da simulação é escapada', async () => {
    expect(await urlDe(() => api.simularNotificacao('São Gonçalo do Abaeté')))
      .toBe('/api/notificacoes/simular?cidade=S%C3%A3o%20Gon%C3%A7alo%20do%20Abaet%C3%A9')
  })

  it('a empresa no CAMINHO é escapada', async () => {
    // Aqui o texto entra no path, não na query: uma `/` no nome da empresa
    // inventaria uma rota que não existe e a gravação voltaria 404.
    expect(await urlDe(() => api.gravarCidades('CEMIG/MG', {})))
      .toBe('/api/cidades/CEMIG%2FMG')
  })
})

// --------------------------------------------------------------------------
// Anexo
// --------------------------------------------------------------------------

describe('anexo', () => {
  it('vai como FormData no campo `arquivo`, SEM Content-Type nosso', async () => {
    // O boundary do multipart quem escreve é o próprio fetch. Se alguém
    // acrescentar `Content-Type: application/json` (ou até
    // `multipart/form-data` na mão), o corpo vai sem boundary e o servidor
    // recebe upload vazio — o anexo some sem erro nenhum na tela.
    stubFetch(resposta({ corpo: { id: 'anexo-1' } }))
    // O que o `<input type=file>` entrega é um File, não um Blob solto.
    const arquivo = new File(['conteúdo'], 'laudo.pdf', { type: 'application/pdf' })

    await api.enviarAnexo(arquivo)

    const { url, opcoes } = unicaChamada()
    expect(url).toBe('/api/anexos')
    expect(opcoes.method).toBe('POST')
    expect(opcoes.headers).toBeUndefined()
    expect(opcoes.body).toBeInstanceOf(FormData)
    // O NOME do campo é o que o servidor procura; e o nome do arquivo tem de
    // sobreviver, senão o anexo chega no OTRS chamado "blob".
    expect([...opcoes.body.keys()]).toEqual(['arquivo'])
    expect(opcoes.body.get('arquivo').name).toBe('laudo.pdf')
    expect(opcoes.body.get('arquivo')).toBe(arquivo)
  })
})

// --------------------------------------------------------------------------
// Saúde: a rota que fala pelo 503
// --------------------------------------------------------------------------

describe('saúde', () => {
  it('503 é resposta VÁLIDA: o corpo é a lista de problemas', async () => {
    // Tratar 503 como falha faria a tela dizer "API fora do ar" no exato
    // momento em que a API está de pé avisando que o executor morreu.
    stubFetch(resposta({ status: 503, corpo: { ok: false, problemas: ['executor parado'] } }))

    await expect(api.saude()).resolves.toEqual({ ok: false, problemas: ['executor parado'] })
  })

  it('401 na saúde NÃO manda para o login', async () => {
    // `saude()` é de propósito fora do `pedir()`. Ela é consultada em laço; se
    // derrubasse a sessão pelo status, um blip do proxy expulsaria o operador
    // do meio de um formulário preenchido.
    const gatilho = vi.fn()
    registrarPerdaDeSessao(gatilho)
    stubFetch(resposta({ status: 401, corpo: { detail: 'Not authenticated' } }))

    await api.saude()

    expect(gatilho).not.toHaveBeenCalled()
  })

  it('sem corpo legível levanta dizendo o status', async () => {
    stubFetch(resposta({ status: 502, semJson: true }))

    await expect(api.saude()).rejects.toThrow('A API respondeu 502 sem corpo legível.')
  })
})

// --------------------------------------------------------------------------
// Constantes
// --------------------------------------------------------------------------

describe('constantes', () => {
  it('o horário padrão que a tela mostra é 07:00', () => {
    // Espelha `HORARIO_AGENDAMENTO_PADRAO` do núcleo. Divergir faria a tela
    // exibir um horário e a API agendar outro — mentira silenciosa.
    expect(HORARIO_PADRAO).toBe('07:00')
  })
})

// --------------------------------------------------------------------------
// A FRONTEIRA: nenhum segredo do servidor pode entrar no bundle
// --------------------------------------------------------------------------
//
// O front NUNCA fala direto com a API. Tudo passa pelo proxy same-origin do
// `web_server.py`, que confere a sessão e SÓ ENTÃO injeta `X-API-Key` e
// `X-Painel-Token`. Se um desses nomes aparecer em código do front, ele vai
// para o bundle — que é texto servido a qualquer navegador. Um `Ctrl+U` e o
// segredo está na mão de quem quiser, e a API deixa de ter dono.
//
// Isto regride calado por definição: o sistema continua funcionando perfeito
// com a chave vazando.

/** Todo arquivo do front que vira bundle. */
function fontesDoFront() {
  const raiz = fileURLToPath(new URL('.', import.meta.url))
  const arquivos = []
  const percorrer = (dir) => {
    for (const entrada of readdirSync(dir, { withFileTypes: true })) {
      const caminho = join(dir, entrada.name)
      if (entrada.isDirectory()) { percorrer(caminho); continue }
      if (!/\.(js|jsx|css|html)$/.test(entrada.name)) continue
      if (entrada.name.endsWith('.test.js')) continue   // testes não vão para o bundle
      arquivos.push({ caminho, texto: readFileSync(caminho, 'utf-8') })
    }
  }
  percorrer(raiz)
  const indice = fileURLToPath(new URL('../index.html', import.meta.url))
  arquivos.push({ caminho: indice, texto: readFileSync(indice, 'utf-8') })
  return arquivos
}

/** Uma linha que é só comentário não chega ao bundle — o esbuild a remove. */
const ehComentario = (linha) => {
  const t = linha.trim()
  return t.startsWith('//') || t.startsWith('*') || t.startsWith('/*')
}

describe('fronteira: o front não conhece segredo nenhum', () => {
  const fontes = fontesDoFront()

  it('o varredor realmente leu o front (senão ele mediria ZERO)', () => {
    // Sem esta trava, um erro de caminho faria a lista vir vazia e os testes
    // abaixo passariam sem olhar arquivo nenhum — exatamente o teste que
    // "passa" medindo nada.
    expect(fontes.length).toBeGreaterThanOrEqual(15)
    const juntos = fontes.map((f) => f.texto).join('\n')
    expect(juntos).toContain('export const api')
    expect(juntos).toContain('registrarPerdaDeSessao')
    expect(fontes.some((f) => f.caminho.endsWith('App.jsx'))).toBe(true)
    expect(fontes.some((f) => f.caminho.endsWith('index.html'))).toBe(true)
  })

  it('nenhum segredo do servidor aparece em CÓDIGO do front', () => {
    const proibidos = /x-api-key|x-painel-token|x-painel-senha|api[_-]?key\s*[:=]/i
    const achados = []
    for (const { caminho, texto } of fontes) {
      texto.split('\n').forEach((linha, i) => {
        if (proibidos.test(linha) && !ehComentario(linha)) {
          achados.push(`${caminho}:${i + 1}: ${linha.trim()}`)
        }
      })
    }
    // Em comentário pode: é o que explica POR QUE eles não estão aqui, e o
    // build os remove. Em código, não.
    expect(achados).toEqual([])
  })

  it('a trava acima sabe distinguir comentário de código', () => {
    // Sem este auto-teste, um `ehComentario` que devolvesse `true` sempre
    // faria o teste anterior passar aprovando qualquer vazamento.
    expect(ehComentario('// o X-API-Key fica no servidor')).toBe(true)
    expect(ehComentario('   * X-Painel-Token idem')).toBe(true)
    expect(ehComentario("  headers: { 'X-API-Key': CHAVE },")).toBe(false)
  })

  it('nenhum fetch do front aponta para fora da origem', () => {
    // Se o front chamasse `http://127.0.0.1:4600` direto, ele precisaria da
    // chave (voltamos ao vazamento) e a API teria de escutar fora do
    // localhost. As duas coisas de uma vez.
    const achados = []
    for (const { caminho, texto } of fontes) {
      texto.split('\n').forEach((linha, i) => {
        if (ehComentario(linha)) return
        if (/fetch\(\s*[`'"]?\s*https?:\/\//i.test(linha)) {
          achados.push(`${caminho}:${i + 1}: ${linha.trim()}`)
        }
      })
    }
    expect(achados).toEqual([])
  })

  it('a base do cliente é o caminho relativo /api', () => {
    const texto = fontes.find((f) => f.caminho.endsWith('api.js')).texto
    expect(texto).toMatch(/const BASE = '\/api'/)
  })
})
