// As duas contas da tela por onde o chamado NASCE.
//
// O que se prova aqui não aparece na tela quando regride: o payload sai, a API
// aceita, o chamado é criado. O erro chega ao OTRS DENTRO do chamado — um
// horário que ninguém combinou no corpo de uma Notificação, uma quantidade de
// postes onde deveria estar "Não informada", um assunto que o operador teve de
// apagar antes de colar o do e-mail. Por isso as asserções abaixo são todas em
// texto literal: o valor esperado está escrito à mão, nunca recalculado a
// partir da mesma expressão que está sendo testada.
import { describe, expect, it } from 'vitest'

import {
  assuntoSugerido, dataDoChamado, montarChamado, problemasDoDestino,
} from './formulario-dados.js'
import {
  TIPO_MUTIRAO, TIPO_NOTIFICACAO, TIPO_TROCA_POSTES, perfilDoTipo,
} from './tipos-servico.js'

const TROCA = perfilDoTipo(TIPO_TROCA_POSTES)
const NOTIFICACAO = perfilDoTipo(TIPO_NOTIFICACAO)
const MUTIRAO = perfilDoTipo(TIPO_MUTIRAO)

// O formulário cheio de um chamado de troca de postes, como o estado da tela
// entrega. Cada teste troca só o que interessa a ele.
const CHEIO = {
  perfil: TROCA,
  empresa: 'OnNet',
  cidade: 'Patos de Minas',
  tipoServico: TIPO_TROCA_POSTES,
  dataObra: '2026-08-20',
  assunto: 'Troca de Postes 20/08/2026 - Patos de Minas',
  localizacao: 'https://maps.google.com/?q=-18,-46',
  texto: 'Detalhes',
  horario: '08:00 às 17:00',
  qtdPostes: '3',
  qtdNaoInformada: false,
  enviarWhats: true,
  arquivos: [],
}

describe('assuntoSugerido', () => {
  it('sem cidade o assunto nasce vazio', () => {
    // O padrão é "o quê, quando, ONDE". Sem o onde não há o que sugerir — e a
    // sugestão pela metade ainda daria trabalho de apagar.
    expect(assuntoSugerido({
      perfil: TROCA, cidade: '', dataObra: '2026-08-20', origem: 'whatsapp',
    })).toBe('')
    expect(assuntoSugerido({
      perfil: NOTIFICACAO, cidade: '', dataObra: '2026-08-20', origem: 'whatsapp',
    })).toBe('')
  })

  it('vindo do grupo de WhatsApp, sugere o assunto padrão', () => {
    expect(assuntoSugerido({
      perfil: TROCA, cidade: 'Patos de Minas', dataObra: '2026-08-20', origem: 'whatsapp',
    })).toBe('Troca de Postes 20/08/2026 - Patos de Minas')
  })

  it('vindo de e-mail, NÃO sugere nada', () => {
    // O operador cola o assunto do próprio e-mail: é o que a equipe reconhece
    // na fila e o que amarra o chamado à conversa. Sugerir aqui seria texto
    // para apagar antes de colar.
    expect(assuntoSugerido({
      perfil: TROCA, cidade: 'Patos de Minas', dataObra: '2026-08-20', origem: 'email',
    })).toBe('')
  })

  it('nos tipos sem origem, sugere sempre — inclusive com origem de e-mail no estado', () => {
    // A origem continua no estado da tela depois de trocar de aba: os rádios
    // somem, o valor não. Se a ordem das duas regras se invertesse, o Mutirão
    // deixaria de sugerir por causa de um rádio que ninguém vê mais.
    expect(assuntoSugerido({
      perfil: NOTIFICACAO, cidade: 'Uberaba', dataObra: '2026-08-20', origem: 'email',
    })).toBe('Notificação 20/08/2026 - Uberaba')
    expect(assuntoSugerido({
      perfil: MUTIRAO, cidade: 'Uberaba', dataObra: '2026-08-20', origem: 'email',
    })).toBe('Mutirão 20/08/2026 - Uberaba')
  })

  it('cada tipo sem origem usa o rótulo DELE, não um texto fixo', () => {
    // Notificação e Mutirão dividem o mesmo ramo. Um texto fixo ali faria o
    // Mutirão nascer com "Notificação" no assunto — e o chamado seria triado
    // pelo que está escrito.
    const nao = assuntoSugerido({
      perfil: NOTIFICACAO, cidade: 'Uberaba', dataObra: '2026-08-20', origem: 'whatsapp',
    })
    const mut = assuntoSugerido({
      perfil: MUTIRAO, cidade: 'Uberaba', dataObra: '2026-08-20', origem: 'whatsapp',
    })
    expect(nao).toBe('Notificação 20/08/2026 - Uberaba')
    expect(mut).toBe('Mutirão 20/08/2026 - Uberaba')
    expect(nao).not.toBe(mut)
  })

  it('o tipo COM origem também usa o rótulo do perfil, não um texto fixo', () => {
    // Até a v1.50.1 este ramo tinha o texto escrito à mão, com "postes" em
    // minúscula, enquanto o rótulo do MESMO tipo começa com maiúscula. Comparar
    // com `TROCA.rotulo` (e não só com a string pronta) é o que impede o literal
    // de voltar: se alguém reescrever o molde à mão, o rótulo e o assunto
    // divergem de novo e este teste cai.
    const assunto = assuntoSugerido({
      perfil: TROCA, cidade: 'Uberaba', dataObra: '2026-12-03', origem: 'whatsapp',
    })
    expect(assunto).toBe(`${TROCA.rotulo} 03/12/2026 - Uberaba`)
    expect(assunto.startsWith(TROCA.rotulo)).toBe(true)
  })

  it('escreve a data no formato brasileiro, não em ISO', () => {
    // O assunto é lido por gente, na fila do OTRS. Dia e mês são diferentes
    // entre si de propósito: com 08/08 a inversão passaria despercebida.
    expect(assuntoSugerido({
      perfil: TROCA, cidade: 'Uberaba', dataObra: '2026-12-03', origem: 'whatsapp',
    })).toBe('Troca de Postes 03/12/2026 - Uberaba')
    expect(assuntoSugerido({
      perfil: MUTIRAO, cidade: 'Uberaba', dataObra: '2026-12-03', origem: 'whatsapp',
    })).toBe('Mutirão 03/12/2026 - Uberaba')
  })
})

describe('dataDoChamado', () => {
  it('com a data preenchida, é ela que vale', () => {
    expect(dataDoChamado('2026-12-03', '2026-08-28')).toBe('2026-12-03')
  })

  it('com a data apagada, repõe a de hoje', () => {
    // O campo não é `required` e `validarDetalhado` não o cobra: dá para apagar
    // e enviar. Sem esta regra o chamado nascia com "Troca de Postes  - Patos
    // de Minas" no assunto — sem data, com espaço duplo — e `data_obra` vazio.
    expect(dataDoChamado('', '2026-08-28')).toBe('2026-08-28')
  })

  it('a data reposta chega ao assunto E ao corpo', () => {
    // As duas contas leem a MESMA data resolvida. Se cada uma resolvesse a sua,
    // o assunto mostraria um dia e o `data_obra` levaria outro.
    const data = dataDoChamado('', '2026-08-28')
    expect(assuntoSugerido({
      perfil: TROCA, cidade: 'Uberaba', dataObra: data, origem: 'whatsapp',
    })).toBe('Troca de Postes 28/08/2026 - Uberaba')
    expect(montarChamado({ ...CHEIO, dataObra: data }).data_obra).toBe('2026-08-28')
  })
})

describe('montarChamado', () => {
  it('leva os campos da tela com os nomes que a API espera', () => {
    const d = montarChamado(CHEIO)

    expect(d.empresa).toBe('OnNet')
    expect(d.cidade).toBe('Patos de Minas')
    expect(d.tipo_servico).toBe(TIPO_TROCA_POSTES)
    expect(d.data_obra).toBe('2026-08-20')
    expect(d.enviar_whatsapp).toBe(true)
  })

  it('apara assunto e localização, mas NÃO o texto', () => {
    // Assunto e localização com espaço nas pontas viram um assunto torto na
    // fila e um link que não abre. Já o texto é o corpo livre do chamado: a
    // quebra de linha e o recuo que o operador colou são conteúdo.
    const d = montarChamado({
      ...CHEIO,
      assunto: '  Troca de Postes 20/08/2026 - Patos  ',
      localizacao: '  https://maps.google.com/?q=-18,-46  ',
      texto: '\nPoste na esquina.\n  Recuado.\n',
    })

    expect(d.assunto).toBe('Troca de Postes 20/08/2026 - Patos')
    expect(d.localizacao).toBe('https://maps.google.com/?q=-18,-46')
    expect(d.texto).toBe('\nPoste na esquina.\n  Recuado.\n')
  })

  it('manda dos anexos só o id, que é o que o servidor usa', () => {
    const d = montarChamado({
      ...CHEIO,
      arquivos: [
        { id: 'a1', nome: 'foto.jpg', tamanho: 2048 },
        { id: 'b2', nome: 'laudo.pdf', tamanho: 9000 },
      ],
    })

    expect(d.anexos).toEqual(['a1', 'b2'])
  })

  it('mantém o horário nos tipos que têm horário', () => {
    expect(montarChamado(CHEIO).horario).toBe('08:00 às 17:00')
    expect(montarChamado({ ...CHEIO, perfil: MUTIRAO, tipoServico: TIPO_MUTIRAO }).horario)
      .toBe('08:00 às 17:00')
  })

  it('tipo sem horário manda o campo VAZIO, e não o horário que sobrou na tela', () => {
    // ESTA é a regra que some sem barulho. O formulário é um só: quem digitou
    // "08:00 às 17:00" numa troca de postes e trocou para Notificação continua
    // com o texto no estado — os campos somem da tela, o estado não. Sem o
    // ternário, aquela hora que ninguém combinou iria no corpo de um chamado
    // de Notificação.
    const d = montarChamado({
      ...CHEIO, perfil: NOTIFICACAO, tipoServico: TIPO_NOTIFICACAO,
    })

    expect(d.horario).toBe('')
    // Vazio, não ausente: quem monta o corpo do chamado no servidor lê
    // `dados["horario"]`, e a chave faltando é KeyError, não campo em branco.
    expect('horario' in d).toBe(true)
  })

  it('tipo sem quantidade manda "Não informada", mesmo com número na tela', () => {
    // Mesma sobra de estado do horário: o "3" digitado na troca de postes
    // continua ali depois de trocar para Notificação.
    const d = montarChamado({
      ...CHEIO, perfil: NOTIFICACAO, tipoServico: TIPO_NOTIFICACAO,
      qtdPostes: '3', qtdNaoInformada: false,
    })

    expect(d.qtd_postes).toBe('Não informada')
  })

  it('marcar "não informada" manda "Não informada", mesmo com número no campo', () => {
    // O input fica desabilitado, não zerado: o número que estava lá antes de
    // marcar a caixa continua no estado.
    const d = montarChamado({ ...CHEIO, qtdPostes: '7', qtdNaoInformada: true })

    expect(d.qtd_postes).toBe('Não informada')
  })

  it('sem marcar nada, manda o número como TEXTO', () => {
    // O campo é `type="number"`; o valor entra na frase do chamado como texto.
    expect(montarChamado({ ...CHEIO, qtdPostes: '12', qtdNaoInformada: false }).qtd_postes)
      .toBe('12')
    expect(montarChamado({ ...CHEIO, qtdPostes: 12, qtdNaoInformada: false }).qtd_postes)
      .toBe('12')
  })
})

describe('Uai Telecom (FlowISP)', () => {
  it('responsáveis viajam para o FlowISP; WhatsApp não', () => {
    const d = montarChamado({ ...CHEIO, empresa: 'Uai Telecom', flowisp: true,
                              responsaveis: ['u-douglas', 'u-carlos'] })
    expect(d.responsaveis).toEqual(['u-douglas', 'u-carlos'])
    expect(d.enviar_whatsapp).toBe(false)
  })

  it('para o OTRS os responsáveis vão vazios, mesmo com sobra marcada', () => {
    const d = montarChamado({ ...CHEIO, flowisp: false, responsaveis: ['u-douglas'] })
    expect(d.responsaveis).toEqual([])
    expect(d.enviar_whatsapp).toBe(true)
  })

  it('FlowISP sem responsável é recusado no campo certo', () => {
    expect(problemasDoDestino({ flowisp: true, responsaveis: [] }))
      .toEqual([{ campo: 'responsaveis', mensagem: 'Escolha ao menos um responsável no FlowISP.' }])
    expect(problemasDoDestino({ flowisp: true, responsaveis: ['u'] })).toEqual([])
    expect(problemasDoDestino({ flowisp: false, responsaveis: [] })).toEqual([])
  })
})
