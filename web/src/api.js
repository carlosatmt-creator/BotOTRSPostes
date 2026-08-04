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
  saude: () => pedir('/saude'),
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

  historico: (limite = 100) => pedir(`/historico?limite=${limite}`),

  async enviarAnexo(arquivo) {
    const dados = new FormData()
    dados.append('arquivo', arquivo)
    return pedir('/anexos', { method: 'POST', body: dados })
  },
}
