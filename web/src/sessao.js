// A camada de SESSÃO do front: quem está logado e o que essa pessoa alcança.
//
// Vive fora dos componentes pelo mesmo motivo de `historico-dados.js`: é a
// parte que dá para provar com teste automatizado, sem navegador. Regra de
// permissão dentro de JSX só se prova clicando.
//
// Nada aqui é proteção — quem protege é o `web_server.py`, que recusa a
// requisição. Isto decide o que MOSTRAR: esconder uma aba que o servidor
// negaria evita o operador clicar e levar um 403 sem entender por quê.

const BASE = '/auth'

async function pedirAuth(rota, opcoes = {}) {
  const resp = await fetch(`${BASE}${rota}`, {
    // O cookie de sessão é HttpOnly: o JS não o lê nem o escreve. Só viaja
    // porque o fetch o inclui — e sem `same-origin` explícito ele não iria.
    credentials: 'same-origin',
    ...opcoes,
  })
  if (!resp.ok) {
    let detalhe = `HTTP ${resp.status}`
    try {
      const corpo = await resp.json()
      if (corpo?.detail) detalhe = typeof corpo.detail === 'string'
        ? corpo.detail : JSON.stringify(corpo.detail)
    } catch { /* sem JSON: fica o código */ }
    const erro = new Error(detalhe)
    erro.status = resp.status
    throw erro
  }
  return resp.status === 204 ? null : resp.json()
}

export const auth = {
  eu: () => pedirAuth('/eu'),
  entrar: (usuario, senha, lembrar) => pedirAuth('/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ usuario, senha, lembrar }),
  }),
  sair: () => pedirAuth('/logout', { method: 'POST' }),
  trocarMinhaSenha: (senha) => pedirAuth('/senha', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ senha }),
  }),
  usuarios: () => pedirAuth('/usuarios'),
  criarUsuario: (usuario, senha, papel) => pedirAuth('/usuarios', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ usuario, senha, papel }),
  }),
  excluirUsuario: (id) => pedirAuth(`/usuarios/${id}`, { method: 'DELETE' }),
  redefinirSenha: (id, senha) => pedirAuth(`/usuarios/${id}/senha`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ senha }),
  }),
}

/**
 * A pessoa logada é administradora?
 *
 * Conservador por definição: sem sessão, sem papel reconhecido, ou com
 * qualquer coisa inesperada no lugar, a resposta é NÃO. Um bug aqui que
 * errasse para "sim" mostraria a aba de Parâmetros a quem o servidor vai
 * recusar — e a pessoa levaria um 403 sem entender o motivo.
 */
export function ehAdmin(sessao) {
  return sessao?.autenticado === true && sessao?.papel === 'admin'
}

/**
 * As sub-abas de Configurações que este usuário pode ver.
 *
 * "Parâmetros do .env" é a única restrita — é onde mora a senha do OTRS.
 * Cidades e Notificações continuam de todos: o operador precisa cadastrar
 * cidade, e tirar isso seria inventar uma limitação que ninguém pediu.
 */
export function subAbasVisiveis(sessao) {
  const todas = [
    { id: 'parametros', rotulo: '🔧 Parâmetros do .env', soAdmin: true },
    { id: 'cidades', rotulo: '🏙️ Cidades', soAdmin: false },
    { id: 'notificacoes', rotulo: '📱 Notificações', soAdmin: false },
    { id: 'usuarios', rotulo: '👥 Usuários', soAdmin: true },
  ]
  return todas.filter((a) => !a.soAdmin || ehAdmin(sessao))
}

/**
 * A sub-aba que deve abrir primeiro.
 *
 * Não pode ser sempre "parametros": para o operador essa aba não existe, e a
 * tela abriria vazia — parecendo defeito. Devolve a primeira que a pessoa
 * realmente vê.
 */
export function subAbaInicial(sessao) {
  return subAbasVisiveis(sessao)[0]?.id ?? 'cidades'
}
