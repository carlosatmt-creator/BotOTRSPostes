// A partição da lista de agendamentos em "em aberto" e "encerrados". Nada
// aqui desenha nada.
//
// Fora de `componentes/Agendados.jsx` porque é o que se prova sem clicar: a
// lista chega numa requisição só e é o front que a corta em duas.

// Mesmos status que o núcleo considera "em aberto" (`AG_STATUS_ABERTOS`).
// Encerrado é o complemento: executado, erro ou cancelado.
export const ABERTOS = ['pendente', 'revisao', 'executando']

/**
 * Corta a lista nas duas seções da tela.
 *
 * Uma chamada só, trazendo tudo: os abertos viram a lista de cima e os
 * encerrados a de baixo. Pedir as duas separadamente daria duas requisições
 * para um filtro que o front faz sozinho.
 *
 * Os encerrados saem do mais recente para o mais antigo: o que acabou de sair
 * interessa mais que o de duas semanas atrás. O `reverse()` é seguro porque
 * incide sobre o array novo do `filter`, não sobre a lista do estado — inverter
 * a lista original no lugar embaralharia a tabela a cada render.
 */
export function particionarAgendamentos(lista) {
  return {
    abertos: lista.filter((a) => ABERTOS.includes(a.status)),
    encerrados: lista.filter((a) => !ABERTOS.includes(a.status)).reverse(),
  }
}
