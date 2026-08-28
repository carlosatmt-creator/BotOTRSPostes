// A leitura do retrato de `/saude` que o cabeçalho usa: os dois limiares que
// decidem a cor dos selos e a lista de chamados criados sem aviso.
//
// Fora do `App.jsx` porque é a parte que dá para provar sem navegador — e
// porque comparar com o limiar errado não quebra nada: pinta o selo de VERDE
// com o disco cheio, que é o defeito mais caro de todos, o que não se vê.

// Reserva para quando o payload não trouxer o limiar (API velha, resposta
// montada na mão pelo `catch` do cabeçalho). São os mesmos números do núcleo.
// Quem manda é sempre o servidor: sem o limiar no payload, a tela ficaria
// verde com o disco em 95% até alguém lembrar de atualizar o número nos dois
// lugares.
export const LIMITE_DISCO_PADRAO = 90
export const LIMITE_EXECUTOR_SEGUNDOS_PADRAO = 420

/**
 * O disco está abaixo do limiar do servidor?
 *
 * Sem retrato de disco (`/saude` ainda não respondeu, ou respondeu sem o
 * bloco) o selo NÃO acusa: alarme por ausência de dado é alarme falso, e é
 * dele que as pessoas aprendem a ignorar o painel.
 */
export function discoSaudavel(disco) {
  return disco == null
    || disco.percentual < (disco.limite_percentual ?? LIMITE_DISCO_PADRAO)
}

/**
 * O executor deu sinal de vida dentro da janela do servidor?
 *
 * Aqui a ausência conta ao contrário do disco, de propósito: executor que
 * NUNCA deu sinal é executor parado — é exatamente o container que não subiu,
 * e nesse estado nenhum chamado agendado é criado.
 */
export function executorSaudavel(executor) {
  return !!executor?.ultimo_sinal
    && (executor.ha_segundos ?? 0) <= (executor.limite_segundos ?? LIMITE_EXECUTOR_SEGUNDOS_PADRAO)
}

/**
 * Os chamados que o `/saude` diz terem sido criados sem avisar ninguém.
 *
 * Vem do próprio retrato, já filtrado pela janela de 24h — a tela não
 * recalcula nada. Sempre uma lista: quem chama itera direto.
 */
export function chamadosSemAviso(saude) {
  return saude?.chamados_sem_aviso?.chamados || []
}
