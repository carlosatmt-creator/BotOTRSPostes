// As duas contas do formulário de abertura: o texto que a tela SUGERE no
// assunto e o objeto que ela MANDA para a API. Nada aqui desenha nada.
//
// Fora de `componentes/Formulario.jsx` porque é o que se prova sem clicar — e
// porque esta é a tela por onde o chamado NASCE: cada campo montado aqui vira
// conteúdo de um chamado real no OTRS. As duas regras que moram neste arquivo
// somem SEM BARULHO se regredirem. Nenhuma delas quebra a tela nem erra uma
// mensagem: elas entregam um chamado com o campo errado dentro, e o defeito
// só aparece depois, na obra, para quem lê o chamado.
//
// Um módulo só para as duas, e não um por função, porque são o mesmo assunto:
// o que esta tela manda para a API. O assunto sugerido é o conteúdo de um
// campo que o `montarChamado` logo abaixo carrega; as duas leem o mesmo
// `perfil` do tipo de serviço e a mesma `cidade`/`dataObra`. Separá-las daria
// dois arquivos de uma função cada, olhando para o mesmo punhado de estado.

/** Data ISO (yyyy-mm-dd) no formato que vai no assunto do chamado. */
const paraBR = (iso) => iso.split('-').reverse().join('/')

/**
 * A data que o chamado leva, dada a do campo e a de hoje.
 *
 * O campo da obra é um `<input type="date">` sem `required`, e `validarDetalhado`
 * não o cobra: dá para apagá-lo e enviar. Vazio ele não some do chamado — ele
 * vira nada no meio do assunto ("Troca de Postes  - Patos de Minas", sem data e
 * com espaço duplo) e um `data_obra` vazio no corpo. Justamente a data pela qual
 * a equipe reconhece o chamado na fila.
 *
 * Repor HOJE, e não recusar o envio, porque a data quase sempre é mesmo a de
 * hoje — é assim que o campo nasce. Recusar cobraria do operador digitar o que
 * o formulário já supunha.
 *
 * Recebe o hoje de FORA em vez de ler o relógio: assim a regra se prova sem
 * depender do dia em que o teste roda.
 */
export const dataDoChamado = (dataObra, hoje) => dataObra || hoje

/**
 * O assunto que a tela sugere sozinha, a partir do que já foi escolhido.
 *
 * Devolve o TEXTO, e só. Quem decide APLICAR é o componente: ele para de
 * sugerir assim que o operador digita o assunto dele, e isso é estado de
 * interação, não regra de negócio.
 *
 * São três regras empilhadas, todas sobre o que a equipe reconhece na fila:
 *
 * - sem cidade o assunto nasce VAZIO. O padrão é "o quê, quando, ONDE"; sem o
 *   onde ele sugeriria um assunto pela metade, e o operador ainda teria de
 *   apagá-lo antes de escrever o certo;
 * - nos tipos SEM origem (Notificação e Mutirão) o assunto sempre nasce
 *   sugerido, com o rótulo do próprio tipo. Lá não existe o caso "veio de
 *   e-mail", então não há motivo para deixar de ajudar;
 * - com origem (Troca de Postes), só no WhatsApp. Vindo do grupo o pedido tem
 *   sempre a mesma cara e vale sugerir; vindo de e-mail o operador cola o
 *   assunto do PRÓPRIO e-mail — que é o que a equipe reconhece na fila e o
 *   que amarra o chamado à conversa. Sugerir ali atrapalharia: seria texto
 *   para apagar antes de colar.
 *
 * O assunto é montado UMA vez, com `perfil.rotulo`, e nenhum texto fixo. Até a
 * v1.50.1 havia dois ramos com o mesmo molde, e o do WhatsApp escrevia "Troca
 * de postes" com p minúsculo enquanto o rótulo do MESMO tipo era "Troca de
 * Postes": os chamados nasciam com uma convenção ou outra conforme o caminho
 * (nos logs, 14 de um jeito e 6 do outro). Por isso os guardas decidem se
 * sugerem, e o molde existe só uma vez — dois iguais voltam a divergir.
 */
export function assuntoSugerido({ perfil, cidade, dataObra, origem }) {
  if (!cidade) return ''
  if (perfil.temOrigem && origem !== 'whatsapp') return ''
  return `${perfil.rotulo} ${paraBR(dataObra)} - ${cidade}`
}

/**
 * O corpo que vai para `criarExecucao` / `criarAgendamento`, montado a partir
 * do estado da tela.
 *
 * Só a MONTAGEM: a chamada da API e o que se faz com a resposta continuam no
 * componente, porque aquilo é fluxo assíncrono e estado, não regra.
 *
 * Duas regras não-óbvias moram aqui, e as duas tratam do mesmo perigo — o
 * formulário é um só para todos os tipos, e trocar de tipo não apaga o que já
 * foi digitado:
 *
 * - `horario` de um tipo que NÃO tem horário vai no valor neutro em vez de
 *   sumir do payload. Mandar sobra de um tipo anterior — um horário digitado
 *   antes de trocar para Notificação — acabaria no CORPO de um chamado que
 *   não deveria tê-lo, dizendo à equipe uma hora que ninguém combinou. E o
 *   campo vai vazio em vez de ausente porque o servidor espera a chave: quem
 *   monta o corpo do chamado lê `dados["horario"]`, não um `.get`;
 * - `qtd_postes` tem TRÊS ramos, e os dois primeiros dão no mesmo texto por
 *   motivos diferentes: o tipo que não tem quantidade (Notificação, Mutirão)
 *   nunca informa uma, e o tipo que tem pode ter sido marcado como "não
 *   informada" pelo operador. O terceiro é o número, convertido para texto
 *   porque é assim que ele entra na frase do chamado.
 *
 * `assunto` e `localizacao` são aparados; `texto` NÃO é — ele é o corpo livre
 * do chamado, onde a quebra de linha e o recuo que o operador colou são
 * conteúdo. Dos anexos vai só o `id`, que é o que o servidor usa para achar o
 * arquivo em `temp_uploads/`; o nome e o tamanho existem para a tela mostrar.
 *
 * `flowisp` (v1.67.0, Uai Telecom) muda dois campos, pelo mesmo motivo do
 * `horario` acima — trocar de empresa não apaga o que já foi marcado:
 *
 * - `responsaveis` só viaja para o FlowISP. Para o OTRS vai VAZIO, nunca a
 *   sobra de quando a Uai estava escolhida;
 * - `enviar_whatsapp` vai FALSE para o FlowISP: a Uai não avisa ninguém por
 *   enquanto (decisão de 02/12/2026), e a caixa marcada numa empresa do OTRS
 *   não pode atravessar a troca.
 */
export function montarChamado({
  perfil, empresa, cidade, tipoServico, dataObra, assunto, localizacao, texto,
  horario, qtdPostes, qtdNaoInformada, enviarWhats, arquivos,
  flowisp = false, responsaveis = [],
}) {
  return {
    empresa, cidade, tipo_servico: tipoServico,
    data_obra: dataObra, assunto: assunto.trim(),
    localizacao: localizacao.trim(), texto,
    horario: perfil.temHorario ? horario : '',
    qtd_postes: !perfil.temQtdPostes ? 'Não informada'
      : (qtdNaoInformada ? 'Não informada' : String(qtdPostes)),
    enviar_whatsapp: flowisp ? false : enviarWhats,
    anexos: arquivos.map((a) => a.id),
    responsaveis: flowisp ? [...responsaveis] : [],
  }
}

/**
 * O que falta para mandar à Uai Telecom: ao menos um responsável.
 *
 * O servidor recusa do mesmo jeito (`validar_dados`), mas a recusa de lá
 * chega como texto solto; aqui ela marca o campo e leva o foco até ele, como
 * os outros erros do formulário. Fora do FlowISP não há o que cobrar.
 */
export function problemasDoDestino({ flowisp, responsaveis }) {
  if (!flowisp || (responsaveis || []).length > 0) return []
  return [{ campo: 'responsaveis', mensagem: 'Escolha ao menos um responsável no FlowISP.' }]
}
