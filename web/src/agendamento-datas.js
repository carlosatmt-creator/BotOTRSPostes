// As duas contas de DATA da escolha de agendamento. Nada aqui desenha nada.
//
// Vive fora de `componentes/Agendamento.jsx` pelo mesmo motivo de
// `historico-dados.js`: é a parte que dá para provar sem subir navegador. E
// aqui isso vale dobrado — o defeito que estas funções corrigem não aparecia
// como erro na tela, aparecia como a tela INTEIRA sumindo.

/**
 * Distância entre o agendamento e a obra, em dias. Mesma regra de
 * `descrever_distancia_da_obra` no núcleo.
 */
export function distanciaDaObra(dataAg, dataObra) {
  const dia = 24 * 60 * 60 * 1000
  const so = (s) => { const d = new Date(`${s}T00:00:00`); return d.getTime() }
  const dias = Math.round((so(dataObra) - so(dataAg)) / dia)
  // Data vazia ou ilegível: `dias` vira NaN e as comparações abaixo seriam
  // todas falsas, escrevendo "D+NaN" na tela. Melhor não afirmar distância
  // nenhuma do que afirmar um disparate.
  if (!Number.isFinite(dias)) return 'distância indefinida'
  if (dias > 0) return `D-${dias}`
  if (dias === 0) return 'no mesmo dia'
  return `D+${Math.abs(dias)}`
}

/**
 * D-1 da obra, em ISO (yyyy-mm-dd).
 *
 * Devolve `''` para data ausente ou ilegível — e isso NÃO é preciosismo: o
 * campo de data é apagável (o próprio controle do navegador tem o botão), e
 * `dataObra` vazio fazia `new Date('T00:00:00')` virar Invalid Date. O
 * `toISOString()` seguinte lançava RangeError DENTRO do efeito, sem nenhum
 * error boundary acima — a tela inteira sumia e o operador perdia o
 * formulário preenchido.
 *
 * Os componentes vêm do calendário LOCAL, e não de `toISOString()`: aquele
 * converte para UTC e, em fuso positivo, devolveria um dia a menos.
 */
export function diaAnterior(dataObraIso) {
  const d = new Date(`${dataObraIso}T00:00:00`)
  if (Number.isNaN(d.getTime())) return ''
  d.setDate(d.getDate() - 1)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/**
 * A sugestão D-1 precisa ser (re)aplicada?
 *
 * Sim quando a assinatura (data da obra, horário, horário lido) mudou — e
 * também quando os campos estão VAZIOS, mesmo com a assinatura igual. É o
 * segundo agendamento seguido: `limpar()` zera data e hora mas não a data
 * da obra, e com o horário em branco nas duas vezes a assinatura não muda.
 * Sem este segundo critério o efeito retornava cedo e o formulário ficava
 * com data e hora vazias, sem sugestão nenhuma.
 */
export function deveReaplicarSugestao(nova, assinatura, dataAg, horaAg) {
  return nova !== assinatura || !dataAg || !horaAg
}
