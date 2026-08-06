// Cliente da API. Tudo relativo a /api, na MESMA origem que serve esta página.
//
// É o que permite a API continuar escutando só em 127.0.0.1: quem fala com ela
// é o `web_server.py`, não o navegador. Consequências que valem lembrar antes
// de "simplificar" isto para chamar a API direto:
//
//   - não há CORS para configurar, porque não há origem cruzada;
//   - o `X-API-Key` fica no servidor. Colocá-lo aqui o entregaria a qualquer
//     um com o devtools aberto.
const BASE = '/api'

// Mesmo valor de `HORARIO_AGENDAMENTO_PADRAO` no núcleo. Fica aqui porque é o
// que a tela MOSTRA quando não dá para ler nada do texto livre; quem decide de
// fato é a API, que aplica o mesmo padrão ao criar sem `executar_em`.
export const HORARIO_PADRAO = '07:00'

// A senha do painel vive em `sessionStorage`: some ao fechar a aba, ao
// contrário do localStorage, que a deixaria no disco até alguém limpar. Ela é
// mandada em toda requisição de configuração porque a API não tem sessão —
// cada chamada se autentica sozinha.
const CHAVE_SENHA = 'otrs_painel_senha'

export const senhaPainel = {
  ler: () => sessionStorage.getItem(CHAVE_SENHA) || '',
  guardar: (v) => sessionStorage.setItem(CHAVE_SENHA, v),
  esquecer: () => sessionStorage.removeItem(CHAVE_SENHA),
}

function comSenha(opcoes = {}) {
  return {
    ...opcoes,
    headers: { ...(opcoes.headers || {}), 'X-Painel-Senha': senhaPainel.ler() },
  }
}

async function pedir(rota, opcoes = {}) {
  const resp = await fetch(`${BASE}${rota}`, opcoes)
  if (!resp.ok) {
    // A API devolve o motivo em `detail`; mostrá-lo é a diferença entre
    // "deu erro" e "a cidade não é dessa empresa".
    let detalhe = `HTTP ${resp.status}`
    try {
      const corpo = await resp.json()
      if (corpo?.detail) detalhe = typeof corpo.detail === 'string'
        ? corpo.detail
        : JSON.stringify(corpo.detail)
    } catch { /* resposta sem JSON: fica o código mesmo */ }
    throw new Error(detalhe)
  }
  return resp.status === 204 ? null : resp.json()
}

const comJson = (metodo, corpo) => ({
  method: metodo,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(corpo),
})

export const api = {
  /**
   * Saúde do sistema. NÃO usa `pedir()` de propósito.
   *
   * Esta rota responde **503 quando há problema**, e o corpo é justamente o
   * que interessa: a lista de `problemas`. Tratar 503 como falha faria a tela
   * dizer "API fora do ar" no exato momento em que a API está de pé e
   * tentando avisar que o executor morreu ou o disco encheu.
   */
  async saude() {
    const resp = await fetch(`${BASE}/saude`)
    try {
      return await resp.json()
    } catch {
      throw new Error(`A API respondeu ${resp.status} sem corpo legível.`)
    }
  },
  cidades: () => pedir('/cidades'),
  lerHorario: (texto) => pedir(`/horario/leitura?texto=${encodeURIComponent(texto)}`),

  // Execução imediata: devolve 202 + id. Quem executa é o executor, sempre —
  // por isso a tela acompanha por `execucao(id)` em vez de esperar a resposta.
  criarExecucao: (dados) => pedir('/execucoes', comJson('POST', dados)),
  execucao: (id) => pedir(`/execucoes/${id}`),
  fila: () => pedir('/execucoes'),

  agendamentos: (somenteAbertos = true) =>
    pedir(`/agendamentos?somente_abertos=${somenteAbertos}`),
  criarAgendamento: (dados) => pedir('/agendamentos', comJson('POST', dados)),
  remarcar: (id, executarEm) =>
    pedir(`/agendamentos/${id}`, comJson('PUT', { executar_em: executarEm })),
  cancelar: (id) => pedir(`/agendamentos/${id}`, { method: 'DELETE' }),
  executarAgora: (id) => pedir(`/agendamentos/${id}/executar`, { method: 'POST' }),

  // Uma PÁGINA do histórico, da mais recente para a mais antiga. A tela pede
  // lote por lote até vir menos que o `limite` (ver `Historico.jsx`): assim
  // nenhuma resposta cresce sem teto e nenhum registro fica de fora.
  historico: (limite = 200, deslocamento = 0) =>
    pedir(`/historico?limite=${limite}&deslocamento=${deslocamento}`),
  status: () => pedir('/status'),
  // Não executa nada: grava um pedido que o executor atende no ciclo seguinte.
  atualizarStatus: () => pedir('/status/atualizar', { method: 'POST' }),

  async enviarAnexo(arquivo) {
    const dados = new FormData()
    dados.append('arquivo', arquivo)
    return pedir('/anexos', { method: 'POST', body: dados })
  },

  changelog: () => pedir('/changelog'),

  // --- configuração: exigem a senha do painel além do token ---
  verificarSenha: (senha) => pedir('/config/acesso', {
    method: 'POST', headers: { 'X-Painel-Senha': senha },
  }),
  lerConfig: () => pedir('/config', comSenha()),
  gravarConfig: (valores) => pedir('/config', comSenha(comJson('PUT', valores))),
  protegerSenha: () => pedir('/config/senha/proteger', comSenha({ method: 'POST' })),
  gravarCidades: (empresa, mapa) =>
    pedir(`/cidades/${encodeURIComponent(empresa)}`, comSenha(comJson('PUT', mapa))),
  lerNotificacoes: () => pedir('/notificacoes', comSenha()),
  gravarNotificacoes: (dados) => pedir('/notificacoes', comSenha(comJson('PUT', dados))),
  simularNotificacao: (cidade) =>
    pedir(`/notificacoes/simular?cidade=${encodeURIComponent(cidade)}`, comSenha()),
  notificacoesEnviadas: (limite = 100) =>
    pedir(`/notificacoes/enviadas?limite=${limite}`, comSenha()),
}
