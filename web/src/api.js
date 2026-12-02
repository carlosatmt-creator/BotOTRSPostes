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

// Quem avisar a aplicação de que a sessão caiu. `App.jsx` registra aqui no
// arranque; sem isso, uma sessão expirada viraria "HTTP 401" solto no meio da
// tela, sem dizer que basta entrar de novo.
let aoPerderSessao = () => {}
export const registrarPerdaDeSessao = (fn) => { aoPerderSessao = fn }

// O `sessao.js` fala com `/auth`, que não passa por `pedir()` — e precisa do
// MESMO aviso: um 401 lá (sessão expirada enquanto alguém estava na aba de
// Usuários) é a mesma sessão caída, e sem isto a tela ficava presa exibindo
// "HTTP 401" até a pessoa recarregar por conta própria.
export const notificarPerdaDeSessao = () => { aoPerderSessao() }

async function pedir(rota, opcoes = {}) {
  // O cookie de sessão é HttpOnly — o JS nem o lê. Ele só viaja porque o fetch
  // o inclui, e sem `same-origin` explícito não iria.
  const resp = await fetch(`${BASE}${rota}`, { credentials: 'same-origin', ...opcoes })
  if (resp.status === 401) {
    // Sessão expirada ou derrubada (logout em outra aba, usuário excluído).
    // Voltar para o login é a única ação útil — repetir a chamada daria 401 de
    // novo, e mostrar o erro cru deixaria a pessoa sem saber o que fazer.
    aoPerderSessao()
    throw new Error('Sua sessão expirou. Entre novamente.')
  }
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
    const resp = await fetch(`${BASE}/saude`, { credentials: 'same-origin' })
    try {
      return await resp.json()
    } catch {
      throw new Error(`A API respondeu ${resp.status} sem corpo legível.`)
    }
  },
  /**
   * Tira um chamado do alerta de "criado sem avisar ninguém".
   *
   * Só admin — quem recusa é o proxy (`PREFIXOS_ADMIN` no web_server.py), não
   * esta função: esconder o botão é cortesia de interface, `curl` não vê botão.
   */
  reconhecerSemAviso: (chamado, quem, motivo = '') =>
    pedir('/reconhecimentos', comJson('POST', { chamado, quem, motivo })),
  cidades: () => pedir('/cidades'),
  // Para onde vai cada empresa (v1.67.0). A regra mora no servidor; a tela só
  // a consulta — ver `destinos.js`.
  destinos: () => pedir('/destinos'),
  // Membros do time INFRA no FlowISP, para a Uai Telecom. Só leitura; o
  // servidor guarda a lista por 10 minutos.
  responsaveisFlowisp: () => pedir('/flowisp/responsaveis'),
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
  // Pedidos de alteração (v1.65.0): o usuário comum remarca e cancela por
  // pedido, e um admin decide. Pedir não muda o agendamento.
  pedidosDeAlteracao: () => pedir('/pedidos-de-alteracao'),
  pedirAlteracao: (id, corpo) => pedir(`/agendamentos/${id}/pedidos`, comJson('POST', corpo)),
  aprovarPedido: (id) => pedir(`/pedidos-de-alteracao/${id}/aprovar`, { method: 'POST' }),
  recusarPedido: (id, motivo) =>
    pedir(`/pedidos-de-alteracao/${id}/recusar`, comJson('POST', motivo ? { motivo } : {})),

  // Sem `executarEm` = abrir agora. Com valor, remarca — e a API recusa data
  // passada, porque o seletor da tela vem com a hora original, que já passou.
  reabrir: (id, executarEm) =>
    pedir(`/agendamentos/${id}/reabrir`,
          comJson('POST', executarEm ? { executar_em: executarEm } : {})),

  // Uma PÁGINA do histórico, da mais recente para a mais antiga. A tela pede
  // lote por lote até vir menos que o `limite` (ver `Historico.jsx`): assim
  // nenhuma resposta cresce sem teto e nenhum registro fica de fora.
  historico: (limite = 200, deslocamento = 0) =>
    pedir(`/historico?limite=${limite}&deslocamento=${deslocamento}`),
  status: () => pedir('/status'),
  // Não executa nada: grava um pedido que o executor atende no ciclo seguinte.
  atualizarStatus: () => pedir('/status/atualizar', { method: 'POST' }),

  // --- fechamento do pai (v1.63.0) ---
  // Nenhuma destas abre navegador: as de escrita gravam um pedido que o
  // executor atende, e a tela acompanha por `fechamentos()`.
  fechamentos: () => pedir('/fechamentos'),
  previaFechamento: (pai) => pedir(`/fechamentos/${encodeURIComponent(pai)}/previa`),
  pedirRespostas: (pai) =>
    pedir(`/fechamentos/${encodeURIComponent(pai)}/respostas`, { method: 'POST' }),
  // Todos de uma vez: o servidor grava os pedidos numa transação só, e o
  // executor lê tudo com UM login (pedidos um a um podiam cair em ciclos
  // diferentes, cada um uma sessão nova no OTRS).
  pedirRespostasDeTodos: () => pedir('/fechamentos/respostas', { method: 'POST' }),
  aprovarFechamento: (corpo) => pedir('/fechamentos', comJson('POST', corpo)),
  cancelarFechamento: (id) => pedir(`/fechamentos/${id}`, { method: 'DELETE' }),

  async enviarAnexo(arquivo) {
    const dados = new FormData()
    dados.append('arquivo', arquivo)
    return pedir('/anexos', { method: 'POST', body: dados })
  },

  changelog: () => pedir('/changelog'),

  // --- configuração ---
  //
  // Não mandam mais `X-Painel-Senha`: desde a v1.42.0 quem autoriza é a SESSÃO,
  // e o segundo segredo que a API exige é injetado pelo `web_server.py` depois
  // de ele conferir o papel. O front não conhece nenhum dos dois.
  lerConfig: () => pedir('/config'),
  gravarConfig: (valores) => pedir('/config', comJson('PUT', valores)),
  protegerSenha: () => pedir('/config/senha/proteger', { method: 'POST' }),
  gravarCidades: (empresa, mapa) =>
    pedir(`/cidades/${encodeURIComponent(empresa)}`, comJson('PUT', mapa)),
  lerNotificacoes: () => pedir('/notificacoes'),
  gravarNotificacoes: (dados) => pedir('/notificacoes', comJson('PUT', dados)),
  simularNotificacao: (cidade) =>
    pedir(`/notificacoes/simular?cidade=${encodeURIComponent(cidade)}`),
  notificacoesEnviadas: (limite = 100) =>
    pedir(`/notificacoes/enviadas?limite=${limite}`),
}
