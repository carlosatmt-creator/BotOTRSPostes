// Para onde vai o chamado de cada empresa (v1.67.0), do ponto de vista da tela.
//
// A REGRA não mora aqui: ela vem do servidor (`GET /destinos`, que lê
// `core/destinos.py`). Este módulo só decide o que a tela faz com ela — quais
// empresas o formulário oferece e como mostrar o número de uma tarefa do
// FlowISP. Uma cópia do mapa empresa → destino aqui seria a segunda fonte da
// verdade, e as duas divergiriam no dia em que entrasse a terceira empresa.

export const DESTINO_OTRS = 'otrs'
export const DESTINO_FLOWISP = 'flowisp'

/**
 * O destino da empresa segundo o que o servidor mandou.
 *
 * Sem `destinos` (ainda carregando, ou a rota falhou) TUDO conta como OTRS —
 * o caminho que existia antes. É o lado seguro: com o OTRS pausado, isso
 * esconde a Uai até a resposta chegar, em vez de oferecer empresa do OTRS.
 */
export function destinoDaEmpresa(destinos, empresa) {
  return destinos?.por_empresa?.[empresa] || destinos?.padrao || DESTINO_OTRS
}

export const ehFlowisp = (destinos, empresa) =>
  destinoDaEmpresa(destinos, empresa) === DESTINO_FLOWISP

/**
 * As empresas que o formulário oferece, em ordem alfabética.
 *
 * - Com o OTRS pausado, só as que NÃO vão para ele. A pausa é do OTRS; a Uai
 *   continua saindo (decisão de 02/12/2026), e a API recusaria as outras com
 *   409 de qualquer jeito — oferecer seria preparar o operador para o erro.
 * - Na aba Notificações e Mutirões (`comTipos`), só as do OTRS: a Uai só
 *   recebe troca de postes, e a validação do servidor recusa o resto.
 */
export function empresasDoFormulario({ cidadesPorEmpresa, destinos, pausado = false,
                                       comTipos = false }) {
  return Object.keys(cidadesPorEmpresa || {})
    .filter((e) => !(pausado && destinoDaEmpresa(destinos, e) === DESTINO_OTRS))
    .filter((e) => !(comTipos && destinoDaEmpresa(destinos, e) !== DESTINO_OTRS))
    .sort((a, b) => a.localeCompare(b, 'pt-BR'))
}

/**
 * Como a tela escreve o número de uma tarefa do FlowISP.
 *
 * O id é um UUID de 36 caracteres e alarga a coluna inteira da tabela; os 8
 * primeiros bastam para reconhecer, e o id completo vai no `title`.
 */
export const idCurto = (id) => String(id || '').trim().slice(0, 8)
