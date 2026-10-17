// As duas contas de data do agendamento.
//
// Rodam em Node puro, sem navegador. O que se prova aqui é o que já tirou a
// tela inteira do ar: `diaAnterior('')` fazia `new Date('T00:00:00')` virar
// Invalid Date, e o `toISOString()` seguinte lançava RangeError DENTRO de um
// efeito, sem error boundary acima. O operador perdia o formulário preenchido
// por ter apagado a data da obra — que o próprio controle do navegador oferece
// apagar, num botãozinho.
import { describe, expect, it } from 'vitest'

import { deveReaplicarSugestao, diaAnterior, distanciaDaObra } from './agendamento-datas.js'

describe('diaAnterior', () => {
  it('devolve o dia anterior à obra, em ISO', () => {
    expect(diaAnterior('2026-08-20')).toBe('2026-08-19')
  })

  it('atravessa a virada de mês, de ano e o 29 de fevereiro', () => {
    // Contas de calendário na mão erram exatamente aqui. O `setDate(-1)` do
    // Date faz certo; o teste existe para ninguém trocá-lo por aritmética de
    // string ou por subtração de 86400000, que quebra no horário de verão.
    expect(diaAnterior('2026-09-01')).toBe('2026-08-31')
    expect(diaAnterior('2026-01-01')).toBe('2025-12-31')
    expect(diaAnterior('2026-03-01')).toBe('2026-02-28')
    expect(diaAnterior('2024-03-01')).toBe('2024-02-29')
  })

  it('preenche mês e dia com zero à esquerda', () => {
    // Sem o `padStart` sairia "2026-8-9", que o `<input type="date">` recusa em
    // silêncio: o campo aparece vazio e a sugestão some sem explicação.
    expect(diaAnterior('2026-08-10')).toBe('2026-08-09')
    expect(diaAnterior('2026-02-10')).toBe('2026-02-09')
  })

  it('usa o calendário LOCAL, não UTC', () => {
    // `toISOString()` converte para UTC e, em fuso positivo, devolveria um dia
    // a menos. Em qualquer fuso, o dia anterior a 20/08 é 19/08.
    const d = new Date('2026-08-20T00:00:00')
    expect(diaAnterior('2026-08-20')).toBe(
      `${d.getFullYear()}-08-${String(d.getDate() - 1).padStart(2, '0')}`,
    )
  })

  it('devolve string vazia para data ausente ou ilegível, sem lançar', () => {
    // ESTE é o teste que faltava. Cada um destes derrubava a tela inteira.
    expect(() => diaAnterior('')).not.toThrow()
    expect(diaAnterior('')).toBe('')
    expect(diaAnterior(undefined)).toBe('')
    expect(diaAnterior(null)).toBe('')
    expect(diaAnterior('2026-13-45')).toBe('')
    expect(diaAnterior('amanhã')).toBe('')
  })
})

describe('distanciaDaObra', () => {
  it('conta os dias que faltam como D-n', () => {
    expect(distanciaDaObra('2026-08-19', '2026-08-20')).toBe('D-1')
    expect(distanciaDaObra('2026-08-13', '2026-08-20')).toBe('D-7')
  })

  it('agendamento no dia da obra não vira D-0', () => {
    // "D-0" leria como distância; o operador precisa ver que é o mesmo dia.
    expect(distanciaDaObra('2026-08-20', '2026-08-20')).toBe('no mesmo dia')
  })

  it('agendamento depois da obra vira D+n', () => {
    // Acontece: o chamado nasceria com a obra já realizada. A tela deixa
    // seguir, mas precisa dizer.
    expect(distanciaDaObra('2026-08-21', '2026-08-20')).toBe('D+1')
    expect(distanciaDaObra('2026-09-01', '2026-08-20')).toBe('D+12')
  })

  it('não escreve "D+NaN" quando falta uma das datas', () => {
    // Sem o guarda de `Number.isFinite`, todas as comparações davam falso e o
    // aviso saía com "D+NaN da troca de postes" — texto que não quer dizer
    // nada, ao lado de uma data que quer.
    expect(distanciaDaObra('2026-08-19', '')).toBe('distância indefinida')
    expect(distanciaDaObra('', '2026-08-20')).toBe('distância indefinida')
    expect(distanciaDaObra('', '')).toBe('distância indefinida')
    expect(distanciaDaObra('2026-08-19', 'amanhã')).toBe('distância indefinida')
  })

  it('atravessa o horário de verão sem errar o dia', () => {
    // A conta é em milissegundos e o dia do horário de verão tem 23 ou 25
    // horas. O `Math.round` é o que segura isso — trocá-lo por `floor` ou
    // `trunc` erraria um dia em outubro/fevereiro, e o erro apareceria uma vez
    // por ano, na véspera de uma obra.
    expect(distanciaDaObra('2026-10-17', '2026-10-19')).toBe('D-2')
    expect(distanciaDaObra('2026-02-14', '2026-02-16')).toBe('D-2')
  })
})

describe('deveReaplicarSugestao', () => {
  it('reaplica quando a assinatura muda', () => {
    expect(deveReaplicarSugestao('2026-10-20||', '2026-10-21||', '2026-10-19', '07:00')).toBe(true)
  })

  it('NÃO desfaz a edição manual com a assinatura igual', () => {
    expect(deveReaplicarSugestao('2026-10-20||', '2026-10-20||', '2026-10-15', '09:30')).toBe(false)
  })

  it('reaplica no 2º agendamento seguido, com horário em branco', () => {
    // `limpar()` zera data e hora; a obra e o horário vazio continuam iguais.
    expect(deveReaplicarSugestao('2026-10-20||', '2026-10-20||', '', '')).toBe(true)
  })
})
