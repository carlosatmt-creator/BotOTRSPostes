/**
 * Tipos de serviço, do ponto de vista da TELA.
 *
 * Espelha `core/tipos_servico.py` e o `PERFIL_POR_TIPO` de `core/robo.py`, mas
 * com um recorte diferente de propósito: lá o perfil decide fila, serviço e
 * SLA no OTRS; aqui decide rótulo e quais campos aparecem. O que os dois
 * compartilham é o **rótulo da data**, porque ele vai tanto no formulário
 * quanto no corpo do chamado — mudou de um lado, mude do outro.
 *
 * Mora fora do componente porque é o que dá para provar sem clicar: dentro do
 * `.jsx` a única forma de verificar seria abrindo a tela.
 */
export const TIPO_TROCA_POSTES = 'troca_postes'
export const TIPO_NOTIFICACAO = 'notificacao'
export const TIPO_MUTIRAO = 'mutirao'

const PERFIS = {
  [TIPO_TROCA_POSTES]: {
    rotulo: 'Troca de Postes',
    rotuloData: 'Data da troca de postes',
    temHorario: true,
    temQtdPostes: true,
    temOrigem: true,        // os rádios "Grupo WhatsApp" / "E-mail"
    agendavel: true,
  },
  [TIPO_NOTIFICACAO]: {
    rotulo: 'Notificação',
    rotuloData: 'Data máxima para responder a notificação',
    temHorario: false,
    temQtdPostes: false,
    temOrigem: false,
    // A data é um PRAZO a cumprir, não uma obra marcada: adiar a criação come
    // justamente o prazo. Por isso a notificação vai para a fila na hora, e a
    // tela nem oferece agendamento.
    agendavel: false,
  },
  [TIPO_MUTIRAO]: {
    rotulo: 'Mutirão',
    rotuloData: 'Data do mutirão',
    temHorario: true,
    temQtdPostes: false,
    temOrigem: false,
    agendavel: true,
  },
}

/** Tipos que a aba "Notificações e Mutirões" oferece, na ordem de exibição. */
export const TIPOS_DA_ABA_NOTIFICACOES = [TIPO_NOTIFICACAO, TIPO_MUTIRAO]

/**
 * Perfil de um tipo. Valor desconhecido cai em troca de postes — igual ao
 * backend, e pelo mesmo motivo: é o comportamento que existia antes de haver
 * tipos, então é o padrão que não surpreende.
 */
export function perfilDoTipo(tipo) {
  return PERFIS[tipo] || PERFIS[TIPO_TROCA_POSTES]
}

/**
 * Valida o formulário conforme o tipo. Devolve `[{campo, mensagem}]`.
 *
 * O `campo` é o `id` do elemento na tela. Existe para a interface poder marcar
 * o campo culpado com `aria-invalid` e ligá-lo à mensagem: sem isso, quem usa
 * leitor de tela ouve "escolha a cidade" e tem que caçar qual dos 15 campos
 * é. A lista de texto puro continua disponível em `validarFormulario()`.
 *
 * A quantidade de postes só é cobrada nos tipos que a têm, quando o operador
 * não marcou "não informada" — aí ficar em branco é o esperado. O input já é
 * `type="number" min="1"`, mas isso só restringe o que dá para DIGITAR, não
 * impede o campo de ficar vazio (um Backspace apaga o "1" inicial); sem esta
 * checagem, um campo esvaziado virava uma string vazia mandada como
 * quantidade, sem nenhum aviso na tela. `campos.qtdPostes` só é olhado
 * quando o chamador de fato manda o campo — chamadas antigas que não sabem
 * de quantidade (como os testes deste arquivo) continuam sem essa checagem.
 */
export function validarDetalhado(tipo, campos) {
  const perfil = perfilDoTipo(tipo)
  const problemas = []
  if (!campos.cidade) problemas.push({ campo: 'cidade', mensagem: 'Escolha a cidade.' })
  if ((campos.assunto || '').trim().length < 5) {
    problemas.push({ campo: 'assunto',
                     mensagem: 'O assunto precisa de pelo menos 5 caracteres.' })
  }
  if (!(campos.localizacao || '').trim()) {
    problemas.push({ campo: 'local', mensagem: 'Localização é obrigatória.' })
  }

  if (perfil.temQtdPostes && !campos.qtdNaoInformada && campos.qtdPostes !== undefined) {
    const n = Number(campos.qtdPostes)
    if (!campos.qtdPostes || !Number.isInteger(n) || n < 1) {
      problemas.push({ campo: 'qtd',
                       mensagem: 'Informe a quantidade de postes (ou marque "não informada").' })
    }
  }

  // Só faz sentido cobrar agendamento de quem pode agendar: a notificação vai
  // para a fila na hora, e cobrar data dela travaria o envio sem motivo.
  if (perfil.agendavel && campos.agendar) {
    if (!campos.dataAg || !campos.horaAg) {
      problemas.push({ campo: 'ag-data',
                       mensagem: 'Escolha a data e a hora do agendamento.' })
    } else if (new Date(`${campos.dataAg}T${campos.horaAg}`) <= (campos.agora || new Date())) {
      problemas.push({ campo: 'ag-data',
                       mensagem: 'O agendamento está no passado. Escolha data e hora futuras.' })
    }
  }
  return problemas
}

/** Só as mensagens. Mantida porque é o que a maior parte da tela precisa. */
export function validarFormulario(tipo, campos) {
  return validarDetalhado(tipo, campos).map((p) => p.mensagem)
}
