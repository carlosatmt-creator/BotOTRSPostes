// Os limiares dos selos do cabeçalho.
//
// Rodam em Node puro, sem navegador. O que se prova aqui é a direção da
// comparação e de onde vem o número: errar qualquer um dos dois não quebra a
// tela — pinta o selo de VERDE com o disco cheio ou com o executor morto. Um
// painel que mente em verde é pior que painel nenhum, porque ninguém vai olhar
// duas vezes.
import { describe, expect, it } from 'vitest'

import {
  LIMITE_DISCO_PADRAO,
  LIMITE_EXECUTOR_SEGUNDOS_PADRAO,
  chamadosSemAviso,
  discoSaudavel,
  executorSaudavel,
} from './saude-dados.js'

describe('disco', () => {
  it('obedece ao limiar que veio no payload, não a um número da tela', () => {
    // O servidor é quem decide o 503. Se a tela repetir o número por conta
    // própria, os dois discordam no dia em que um deles mudar.
    expect(discoSaudavel({ percentual: 85, limite_percentual: 80 })).toBe(false)
    expect(discoSaudavel({ percentual: 85, limite_percentual: 90 })).toBe(true)
  })

  it('acusa quando o disco passou do limiar', () => {
    expect(discoSaudavel({ percentual: 95, limite_percentual: 90 })).toBe(false)
  })

  it('exatamente no limiar já conta como problema', () => {
    // A comparação é `<`, não `<=`: no limiar o servidor já responde 503, e
    // selo verde ao lado de "Sistema com problema" é o pior dos dois mundos.
    expect(discoSaudavel({ percentual: 90, limite_percentual: 90 })).toBe(false)
    expect(discoSaudavel({ percentual: 89.9, limite_percentual: 90 })).toBe(true)
  })

  it('cai no padrão quando o payload não traz limiar', () => {
    expect(discoSaudavel({ percentual: LIMITE_DISCO_PADRAO - 1 })).toBe(true)
    expect(discoSaudavel({ percentual: LIMITE_DISCO_PADRAO })).toBe(false)
  })

  it('limiar zero é limiar, não ausência', () => {
    // `??` e não `||`: com `||` um limiar de 0 viraria 90 calado.
    expect(discoSaudavel({ percentual: 1, limite_percentual: 0 })).toBe(false)
  })

  it('fica calado sem retrato de disco', () => {
    // `/saude` ainda não respondeu, ou o `catch` do cabeçalho montou a resposta
    // na mão. Acusar por ausência de dado é alarme falso — e é dele que as
    // pessoas aprendem a ignorar o painel.
    expect(discoSaudavel(undefined)).toBe(true)
    expect(discoSaudavel(null)).toBe(true)
  })
})

describe('executor', () => {
  it('está vivo quando o último sinal cabe na janela do servidor', () => {
    expect(executorSaudavel({
      ultimo_sinal: '2026-08-27T10:00:00', ha_segundos: 30, limite_segundos: 420,
    })).toBe(true)
  })

  it('acusa quando o sinal envelheceu além do limiar', () => {
    // Executor parado = agendamento que não vira chamado. É o alarme mais caro
    // do cabeçalho.
    expect(executorSaudavel({
      ultimo_sinal: '2026-08-27T08:00:00', ha_segundos: 3600, limite_segundos: 420,
    })).toBe(false)
  })

  it('exatamente no limiar ainda conta como vivo', () => {
    // Aqui a comparação é `<=`, ao contrário do disco. A diferença é
    // deliberada: o sinal chega em intervalos, e recusar o valor exato faria o
    // selo piscar vermelho a cada batida que chegasse no limite.
    expect(executorSaudavel({ ultimo_sinal: 'x', ha_segundos: 420, limite_segundos: 420 })).toBe(true)
    expect(executorSaudavel({ ultimo_sinal: 'x', ha_segundos: 421, limite_segundos: 420 })).toBe(false)
  })

  it('cai no padrão quando o payload não traz limiar', () => {
    expect(executorSaudavel({
      ultimo_sinal: 'x', ha_segundos: LIMITE_EXECUTOR_SEGUNDOS_PADRAO,
    })).toBe(true)
    expect(executorSaudavel({
      ultimo_sinal: 'x', ha_segundos: LIMITE_EXECUTOR_SEGUNDOS_PADRAO + 1,
    })).toBe(false)
  })

  it('sem sinal nenhum, está PARADO — ao contrário do disco', () => {
    // O contraste com o disco é o ponto: executor que nunca deu sinal é o
    // container que não subiu, e nesse estado nenhum chamado agendado é criado.
    // Ausência aqui é informação, não falta de informação.
    expect(executorSaudavel(undefined)).toBe(false)
    expect(executorSaudavel(null)).toBe(false)
    expect(executorSaudavel({})).toBe(false)
    expect(executorSaudavel({ ultimo_sinal: null, ha_segundos: 1 })).toBe(false)
  })
})

describe('chamados sem aviso', () => {
  it('devolve a lista que o servidor mandou', () => {
    const saude = { chamados_sem_aviso: { chamados: ['2026080100001', '2026080100002'] } }
    expect(chamadosSemAviso(saude)).toEqual(['2026080100001', '2026080100002'])
  })

  it('devolve lista vazia em vez de undefined quando não há nada', () => {
    // Quem chama itera direto (`semAviso.map`). Um `undefined` aqui derrubaria
    // o cabeçalho inteiro no primeiro `/saude` que não trouxesse o bloco.
    expect(chamadosSemAviso(undefined)).toEqual([])
    expect(chamadosSemAviso(null)).toEqual([])
    expect(chamadosSemAviso({})).toEqual([])
    expect(chamadosSemAviso({ chamados_sem_aviso: {} })).toEqual([])
    expect(chamadosSemAviso({ chamados_sem_aviso: null })).toEqual([])
  })
})
