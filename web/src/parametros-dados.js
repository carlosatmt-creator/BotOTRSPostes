// A montagem do objeto que a aba Parâmetros grava no `.env`. Nada aqui
// desenha nada.
//
// Fora de `componentes/ConfigParametros.jsx` porque é a parte que dá para
// provar sem clicar — e porque aqui o defeito não é visual: é a chave errada,
// ou a chave A MAIS, indo para um arquivo que o robô lê na próxima execução.
// A tela não mostraria nada de diferente; o robô é que não entraria mais.
//
// Vive separado de `notificacoes-dados.js` (a aba irmã) de propósito: as duas
// abas moram na mesma tela, mas montam payloads de formatos que não têm nada
// em comum — um mapa achatado de chaves do `.env` contra uma árvore de
// supervisores. Juntá-las num módulo só daria um arquivo onde a única coisa
// compartilhada seria o nome.

// As chaves que viajam como NÚMERO. O `.env` é texto e os campos da tela são
// `<input type="number">`, que entrega string mesmo assim — sem a conversão,
// `TIMEOUT_PADRAO` chegaria à API como "30" e a validação numérica de lá
// recusaria a gravação inteira.
export const NUMERICOS = ['TIMEOUT_PADRAO', 'TIMEOUT_LOGIN', 'TIMEOUT_NAVEGACAO',
                          'NUMERO_TENTATIVAS', 'DELAY_ENTRE_TENTATIVAS']

/**
 * O corpo do PUT de configuração, montado a partir do estado da tela.
 *
 * Três regras, e a terceira é a que importa:
 *
 * 1. Só as chaves da lista viajam. O GET de configuração devolve mais coisa do
 *    que a tela edita (`senha_configurada`, por exemplo), e reenviar tudo
 *    escreveria no `.env` campos que ninguém mexeu.
 *
 * 2. Campo vazio, nulo ou ausente é OMITIDO. Omitir é "não mexer"; mandar
 *    string vazia seria apagar.
 *
 * 3. SENHA EM BRANCO SIGNIFICA MANTER, NUNCA APAGAR. O campo de senha vem
 *    vazio na tela de propósito — a senha salva não é reexibida, e ninguém
 *    quer vê-la. Se o "vazio" da tela virasse `SENHA: ""` no payload, a
 *    credencial do OTRS seria apagada do `.env` e o robô ficaria SEM LOGIN na
 *    próxima execução — uma falha que só apareceria muito longe daqui, no
 *    executor, horas depois, para quem não mexeu em nada.
 *
 * `MODO_HEADLESS` é a exceção do item 2 e vai SEMPRE: é booleano, e o valor
 * legítimo `false` é indistinguível de "vazio" no teste do item 2. Sem enviar
 * sempre, desmarcar a caixa não teria efeito nenhum — a caixa voltaria marcada
 * na próxima carga e ninguém entenderia por quê.
 *
 * A conta do FlowISP (v1.67.0, Uai Telecom) segue as mesmas regras: o e-mail
 * só viaja preenchido, e a senha em branco é MANTER — apagá-la deixaria a Uai
 * sem tarefa na próxima execução, com o mesmo "erro longe daqui" do OTRS.
 */
export function montarParametros(config, senhaOtrs, senhaFlowisp = '') {
  const enviar = {}
  for (const chave of ['USUARIO', 'URL_SISTEMA', 'FLOWISP_EMAIL', ...NUMERICOS]) {
    if (config[chave] !== undefined && config[chave] !== null && config[chave] !== '') {
      enviar[chave] = NUMERICOS.includes(chave) ? Number(config[chave]) : config[chave]
    }
  }
  enviar.MODO_HEADLESS = !!config.MODO_HEADLESS
  // Senha em branco significa MANTER, como sempre foi no painel: mandar
  // vazio apagaria a credencial e o robô ficaria sem login na próxima
  // execução — erro que só apareceria longe daqui.
  if (senhaOtrs.trim()) enviar.SENHA = senhaOtrs
  if (senhaFlowisp.trim()) enviar.FLOWISP_SENHA = senhaFlowisp
  return enviar
}
