// O que cada papel enxerga na tela (v1.65.0).
//
// ISTO É CORTESIA, NÃO SEGURANÇA. Quem recusa de verdade é o proxy
// (`ROTAS_DO_OPERADOR` no `web_server.py`), que devolve 403 para qualquer rota
// fora da lista do usuário comum — `curl` não vê aba. Aqui só se evita mostrar
// uma tela que ia falhar.

/** Abas do usuário comum: decisão de 10/11/2026. */
export const ABAS_DO_OPERADOR = ['formulario', 'agendados', 'historico']

export const ehAdmin = (papel) => papel === 'admin'

/** As abas que este papel vê, na ordem original. Papel desconhecido = o mínimo. */
export function abasVisiveis(abas, papel) {
  if (ehAdmin(papel)) return abas
  return abas.filter((a) => ABAS_DO_OPERADOR.includes(a.id))
}

/**
 * A aba que de fato se mostra. Se a escolhida não é deste papel — por exemplo,
 * o admin saiu e um usuário comum entrou na mesma tela —, cai na primeira.
 */
export function abaEfetiva(aba, abas, papel) {
  const visiveis = abasVisiveis(abas, papel)
  return visiveis.some((a) => a.id === aba) ? aba : visiveis[0]?.id
}
