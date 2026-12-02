// A montagem do corpo que grava no `.env`.
//
// Roda em Node puro, sem navegador. O que se prova aqui é o que nenhuma tela
// mostraria: a chave a mais, a chave com o tipo errado, e sobretudo a SENHA
// vazia — que apagaria a credencial do OTRS e deixaria o robô sem login na
// execução seguinte, longe daqui e sem ninguém tendo mexido na senha.
import { describe, expect, it } from 'vitest'

import { NUMERICOS, montarParametros } from './parametros-dados.js'

// Um estado de tela completo e plausível: é o que o GET de configuração
// devolve, já com os campos numéricos como STRING (é o que o
// `<input type="number">` entrega, mesmo sendo "number").
const CONFIG = {
  USUARIO: 'robo.postes',
  URL_SISTEMA: 'https://otrs.exemplo.com.br/otrs/index.pl',
  TIMEOUT_PADRAO: '30',
  TIMEOUT_LOGIN: '45',
  TIMEOUT_NAVEGACAO: '60',
  NUMERO_TENTATIVAS: '3',
  DELAY_ENTRE_TENTATIVAS: '5',
  MODO_HEADLESS: true,
}

describe('montarParametros — a regra da senha', () => {
  it('senha em branco NÃO vai no payload — nem como chave vazia', () => {
    // O teste mais importante do arquivo. `SENHA: ''` chegaria à API como uma
    // alteração pedida e apagaria a credencial no `.env`.
    //
    // A conferência é pela PRESENÇA da chave, não pelo valor: um
    // `expect(enviar.SENHA).toBeFalsy()` passaria feliz com `SENHA: ''`, que é
    // exatamente o defeito.
    const enviar = montarParametros(CONFIG, '')
    expect('SENHA' in enviar).toBe(false)
    expect(Object.keys(enviar)).not.toContain('SENHA')
  })

  it('senha só de espaços também significa MANTER', () => {
    // Espaço sobrando é acidente de teclado, não uma senha nova. Sem o `trim`
    // do guarda, `SENHA: '   '` viraria a credencial de produção e o robô
    // erraria o login na execução seguinte.
    for (const branco of [' ', '   ', '\t', '\n', ' \t ']) {
      expect('SENHA' in montarParametros(CONFIG, branco)).toBe(false)
    }
  })

  it('senha digitada vai no payload, EXATAMENTE como digitada', () => {
    const enviar = montarParametros(CONFIG, 'S3nh@ do OTRS')
    expect(enviar.SENHA).toBe('S3nh@ do OTRS')
  })

  it('senha com espaço nas pontas não é aparada antes de gravar', () => {
    // O `trim` do guarda decide SE grava; ele não pode decidir O QUE grava.
    // Uma senha real pode ter espaço nas pontas, e aparar aqui gravaria no
    // `.env` uma credencial diferente da que a pessoa digitou — de novo com a
    // falha só aparecendo no login do robô.
    expect(montarParametros(CONFIG, ' segredo ').SENHA).toBe(' segredo ')
    expect(montarParametros(CONFIG, 'segredo ').SENHA).toBe('segredo ')
  })
})

describe('montarParametros — quais chaves viajam', () => {
  it('manda as sete chaves editáveis e mais nada', () => {
    const enviar = montarParametros(CONFIG, '')
    expect(Object.keys(enviar).sort()).toEqual([
      'DELAY_ENTRE_TENTATIVAS', 'MODO_HEADLESS', 'NUMERO_TENTATIVAS',
      'TIMEOUT_LOGIN', 'TIMEOUT_NAVEGACAO', 'TIMEOUT_PADRAO',
      'URL_SISTEMA', 'USUARIO',
    ])
  })

  it('descarta o que veio do GET e a tela não edita', () => {
    // O GET devolve mais do que a tela mexe. Reenviar tudo escreveria no
    // `.env` campos que ninguém tocou — e `senha_configurada`, que é um
    // relatório da API, viraria uma variável de ambiente inventada.
    const enviar = montarParametros(
      { ...CONFIG, senha_configurada: true, VERSAO: '1.45.0', LOG_NIVEL: 'DEBUG' },
      '',
    )
    expect('senha_configurada' in enviar).toBe(false)
    expect('VERSAO' in enviar).toBe(false)
    expect('LOG_NIVEL' in enviar).toBe(false)
  })

  it('o payload inteiro, com os tipos que a API espera', () => {
    // `toEqual` distingue 30 de '30': trocar a conversão por string faz este
    // teste falhar.
    expect(montarParametros(CONFIG, 'nova')).toEqual({
      USUARIO: 'robo.postes',
      URL_SISTEMA: 'https://otrs.exemplo.com.br/otrs/index.pl',
      TIMEOUT_PADRAO: 30,
      TIMEOUT_LOGIN: 45,
      TIMEOUT_NAVEGACAO: 60,
      NUMERO_TENTATIVAS: 3,
      DELAY_ENTRE_TENTATIVAS: 5,
      MODO_HEADLESS: true,
      SENHA: 'nova',
    })
  })
})

describe('montarParametros — a conversão numérica', () => {
  it('converte para número SÓ os cinco numéricos', () => {
    const enviar = montarParametros(CONFIG, '')
    for (const chave of NUMERICOS) {
      expect(typeof enviar[chave]).toBe('number')
    }
    // O usuário e a URL continuam texto. `Number('robo.postes')` seria NaN, e
    // NaN não sobrevive ao JSON: viraria `null` no corpo da requisição.
    expect(enviar.USUARIO).toBe('robo.postes')
    expect(typeof enviar.USUARIO).toBe('string')
    expect(typeof enviar.URL_SISTEMA).toBe('string')
  })

  it('um usuário que parece número continua texto', () => {
    // Cadastro de OTRS com login só de dígitos existe. Convertê-lo comeria o
    // zero à esquerda e o robô tentaria entrar como outra pessoa.
    const enviar = montarParametros({ ...CONFIG, USUARIO: '00721' }, '')
    expect(enviar.USUARIO).toBe('00721')
  })
})

describe('montarParametros — campo vazio é OMITIR, não zerar', () => {
  it('numérico apagado na tela não vira 0', () => {
    // Sem o guarda de vazio, `Number('')` é 0 — e `NUMERO_TENTATIVAS: 0`
    // gravado no `.env` significa nenhuma tentativa: o robô desistiria antes
    // de tentar. `TIMEOUT_PADRAO: 0` é do mesmo tamanho de estrago.
    const enviar = montarParametros(
      { ...CONFIG, NUMERO_TENTATIVAS: '', TIMEOUT_PADRAO: '' }, '',
    )
    expect('NUMERO_TENTATIVAS' in enviar).toBe(false)
    expect('TIMEOUT_PADRAO' in enviar).toBe(false)
    // e os outros continuam indo
    expect(enviar.TIMEOUT_LOGIN).toBe(45)
  })

  it('texto apagado na tela não vira string vazia no .env', () => {
    const enviar = montarParametros({ ...CONFIG, USUARIO: '', URL_SISTEMA: '' }, '')
    expect('USUARIO' in enviar).toBe(false)
    expect('URL_SISTEMA' in enviar).toBe(false)
  })

  it('chave nula ou ausente no estado também é omitida', () => {
    const { TIMEOUT_LOGIN, ...semLogin } = CONFIG
    const enviar = montarParametros({ ...semLogin, TIMEOUT_NAVEGACAO: null }, '')
    expect('TIMEOUT_LOGIN' in enviar).toBe(false)
    expect('TIMEOUT_NAVEGACAO' in enviar).toBe(false)
  })

  it('o zero legítimo continua viajando', () => {
    // `0` não é vazio. O guarda testa `''`, `null` e `undefined` um a um
    // justamente para não confundir os três com um zero que alguém digitou.
    const enviar = montarParametros({ ...CONFIG, DELAY_ENTRE_TENTATIVAS: '0' }, '')
    expect(enviar.DELAY_ENTRE_TENTATIVAS).toBe(0)
  })
})

describe('montarParametros — MODO_HEADLESS', () => {
  it('vai sempre, inclusive quando é false', () => {
    // Se o `false` fosse tratado como "vazio" e omitido, desmarcar a caixa não
    // teria efeito nenhum: ela voltaria marcada na próxima carga.
    const enviar = montarParametros({ ...CONFIG, MODO_HEADLESS: false }, '')
    expect('MODO_HEADLESS' in enviar).toBe(true)
    expect(enviar.MODO_HEADLESS).toBe(false)
  })

  it('ausente vira false, e nunca undefined', () => {
    const { MODO_HEADLESS, ...sem } = CONFIG
    expect(montarParametros(sem, '').MODO_HEADLESS).toBe(false)
  })

  it('sai booleano de verdade, não o valor cru', () => {
    // O `.env` guarda "true"/"false"; um `MODO_HEADLESS: 'sim'` cru chegaria à
    // API como texto e a leitura de lá o interpretaria por conta própria.
    expect(montarParametros({ ...CONFIG, MODO_HEADLESS: 'sim' }, '').MODO_HEADLESS).toBe(true)
    expect(montarParametros({ ...CONFIG, MODO_HEADLESS: 0 }, '').MODO_HEADLESS).toBe(false)
  })
})

describe('conta do FlowISP (v1.67.0)', () => {
  it('e-mail e senha viajam quando preenchidos', () => {
    const enviar = montarParametros({ ...CONFIG, FLOWISP_EMAIL: 'carlos@uai' }, '', 'S3nh@')
    expect(enviar.FLOWISP_EMAIL).toBe('carlos@uai')
    expect(enviar.FLOWISP_SENHA).toBe('S3nh@')
  })

  it('senha em branco MANTÉM: a chave nem viaja', () => {
    for (const branco of ['', '   ']) {
      expect('FLOWISP_SENHA' in montarParametros(CONFIG, '', branco)).toBe(false)
    }
    expect('FLOWISP_SENHA' in montarParametros(CONFIG, '')).toBe(false)
  })

  it('e-mail vazio não viaja (vazio seria apagar)', () => {
    expect('FLOWISP_EMAIL' in montarParametros({ ...CONFIG, FLOWISP_EMAIL: '' }, '')).toBe(false)
  })
})
