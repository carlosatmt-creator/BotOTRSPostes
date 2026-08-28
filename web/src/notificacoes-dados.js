// A montagem do objeto que a aba Notificações grava. Nada aqui desenha nada.
//
// Fora de `componentes/ConfigNotificacoes.jsx` porque é o que se prova sem
// clicar — e porque este payload decide QUEM RECEBE o WhatsApp de uma troca de
// poste. Nada do que ele erra aparece na tela: o nome com espaço sobrando, a
// regional que devia ter sido filtrada, o `ativo` invertido. O que aparece é,
// dias depois, um supervisor que não foi avisado de uma obra na cidade dele.
//
// Separado de `parametros-dados.js` (a aba irmã) porque as duas abas só
// dividem a tela: uma monta um mapa achatado de chaves do `.env`, a outra uma
// árvore de supervisores, regionais e exceções. Não há uma linha de código em
// comum entre as duas para justificar um módulo só.

/**
 * O corpo que vai para `gravarNotificacoes`, montado a partir do estado da
 * tela.
 *
 * As três coleções chegam em formatos DIFERENTES do que a API guarda, porque
 * a tela precisa de listas (para ter linhas editáveis, com ordem e com linha
 * em branco) enquanto a API guarda mapas. Converter é o serviço daqui.
 *
 * `supervisores` é a lista de linhas da tabela (`{nome, numero, ativo}`) e
 * vira o mapa `nome → {numero, ativo}`:
 *
 * - o nome é APARADO porque ele é a CHAVE: "Marcos " e "Marcos" viram dois
 *   supervisores distintos, e a atribuição da regional aponta para um só dos
 *   dois. O outro nunca recebe nada;
 * - a linha sem nome é descartada — a tabela ganha uma linha vazia a cada
 *   clique em "Acrescentar supervisor", e uma chave `""` no mapa seria um
 *   supervisor sem nome recebendo atribuições;
 * - o número também é aparado: ele vai para o WhatsApp, e espaço nas pontas
 *   quebra o destino;
 * - `ativo` sai booleano de verdade. É o que suspende os avisos de alguém sem
 *   perder as atribuições — invertê-lo cala quem devia receber, ou faz
 *   escrever para quem está de férias.
 *
 * `excecoes` é a lista de linhas `{cidade, supervisor}` e vira o mapa
 * `cidade → supervisor`. Linha INCOMPLETA é descartada: a tabela também nasce
 * com linha vazia, e uma exceção pela metade ou apagaria a cidade do mapa ou
 * apontaria uma cidade para ninguém — que não é o mesmo que "cair na regra da
 * regional", é o mesmo que não notificar.
 *
 * `por_regional` já vem do estado como mapa; o que se faz é tirar as regionais
 * com supervisor vazio. Vazio ali é o "— não notificar —" do seletor, e
 * gravá-lo encheria o arquivo de regionais apontando para `""` — que a API
 * recusa como supervisor inexistente, derrubando o salvamento inteiro por
 * causa de uma regional que a pessoa nem quis atribuir.
 *
 * A `copia_fixa` passa como está: quem a edita é a própria tela, campo a
 * campo. O padrão só entra quando ela ainda não existe na configuração.
 */
export function montarNotificacoes(notif, supervisores, excecoes) {
  const mapaSup = {}
  for (const s of supervisores) {
    const nome = s.nome.trim()
    if (nome) mapaSup[nome] = { numero: s.numero.trim(), ativo: !!s.ativo }
  }
  const porCidade = {}
  for (const e of excecoes) {
    if (e.cidade && e.supervisor) porCidade[e.cidade] = e.supervisor
  }
  const porRegional = {}
  for (const [reg, sup] of Object.entries(notif.por_regional || {})) {
    if (sup) porRegional[reg] = sup
  }
  return {
    enviar_supervisor: !!notif.enviar_supervisor,
    supervisores: mapaSup,
    por_regional: porRegional,
    por_cidade: porCidade,
    copia_fixa: notif.copia_fixa || { ativo: false, nome: 'Cópia fixa', numero: '' },
  }
}
