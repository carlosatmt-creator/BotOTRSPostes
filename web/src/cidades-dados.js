// A conferência e a montagem do mapa de cidades que a aba Configurações envia
// à API. Nada aqui desenha nada.
//
// Fora de `componentes/ConfigCidades.jsx` porque é o que se prova sem clicar —
// e porque o defeito que a conferência evita é SILENCIOSO: o objeto JS colapsa
// chave repetida sem avisar, e o que se perde junto é a regional, que decide a
// fila ROT do chamado filho.

/**
 * Nomes de cidade repetidos entre as linhas da tabela, sem repetir o aviso.
 *
 * Compara normalizando (`trim` + `toLowerCase`) porque é assim que a repetição
 * machuca: duas linhas com a MESMA chave viram uma só no objeto enviado, a de
 * baixo sobrescrevendo a de cima. O servidor recusa repetição
 * (`validar_mapa_cidades`), mas nunca chega a ver esta — o JSON já sai com uma
 * chave só. Por isso a conferência é aqui.
 *
 * Devolve o texto como o operador digitou (só aparado), que é o que ele
 * precisa achar na tela; a normalização serve para comparar, não para exibir.
 * Linha em branco não é repetição de nada e sai da conta.
 */
export function cidadesRepetidas(linhas) {
  const vistas = new Set()
  const repetidas = []
  for (const { cidade } of linhas) {
    const chave = (cidade || '').trim().toLowerCase()
    if (!chave) continue
    if (vistas.has(chave)) repetidas.push((cidade || '').trim())
    vistas.add(chave)
  }
  return [...new Set(repetidas)]
}

/**
 * O mapa de cidades com as empresas de destino próprio já presentes.
 *
 * A Uai Telecom (v1.67.0) nasce SEM cidade nenhuma, e o seletor da aba lista
 * as empresas do mapa de cidades — sem isto ela não apareceria, e a primeira
 * cidade não teria por onde entrar. Quem já tem cidades fica como veio.
 */
export function comEmpresasDeDestino(porEmpresa, destinos) {
  const vazias = Object.fromEntries(
    Object.keys(destinos?.por_empresa || {}).map((e) => [e, {}]))
  return { ...vazias, ...porEmpresa }
}

/**
 * O mapa `cidade → regional` que vai para a API.
 *
 * Linha sem cidade é descartada (a tabela ganha linha vazia a cada clique em
 * "Acrescentar cidade"); regional vazia é mantida, porque é o servidor quem
 * responde o aviso de "regional sem fila ROT mapeada" — engolir a linha aqui
 * esconderia justamente a condição que faz a automação parar depois de criar o
 * chamado pai.
 */
export function montarMapaCidades(linhas) {
  const mapa = {}
  for (const { cidade, regional } of linhas) {
    const c = (cidade || '').trim()
    if (c) mapa[c] = (regional || '').trim()
  }
  return mapa
}
