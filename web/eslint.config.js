// Existe por causa de UM defeito que nem os testes nem o build pegam.
//
// Em 28/08/2026, ao extrair regras do `Formulario.jsx`, comprovou-se o
// seguinte: tirar `montarChamado` da linha de import e DEIXAR a chamada no
// corpo passa nos 186 testes E no `npm run build`. O bundle é gerado, o deploy
// sobe, e o defeito só aparece como `ReferenceError` em RUNTIME — no clique de
// "Iniciar Automação", ou seja, na hora de abrir o chamado.
//
// O motivo é simples: o build é um empacotador, não um verificador. Ele pega
// erro de SINTAXE (um import no meio de um bloco multi-linha quebra a
// compilação, e foi assim que um erro desses foi pego antes) e não pega
// binding faltando. E nenhum teste importa `.jsx` — os testes cobrem os
// módulos `.js` extraídos, que é justamente onde o import pode ficar para trás.
//
// Daí uma regra só: `no-undef`. Não é um padrão de estilo, é a rede que faltava.
//
// O que ela NÃO pega, para não passar segurança falsa: componente indefinido
// usado como `<Foo />`. O ESLint sozinho não liga identificador de JSX a
// variável — isso exigiria o `eslint-plugin-react`. Aqui o alvo é a chamada de
// função, que é o caso do defeito comprovado.
import globals from 'globals'

export default [
  { ignores: ['dist/**'] },
  {
    files: ['src/**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: 'module',
      // O front é JSX sem TypeScript; o parser padrão dá conta com esta chave.
      parserOptions: { ecmaFeatures: { jsx: true } },
      // `window`, `document`, `fetch`, `FormData`, `localStorage`: sem isto o
      // `no-undef` acusaria o navegador inteiro.
      globals: {
        ...globals.browser,
        // Injetado pelo Vite em tempo de build (`define`, em vite.config.js).
        // Não existe no fonte de propósito: é a versão do `package.json` do
        // projeto, lida na hora de empacotar. O `versao.js` já confere o
        // `typeof` antes de usá-lo, para o `npm run dev` não quebrar.
        __VERSAO_BUILD__: 'readonly',
      },
    },
    rules: { 'no-undef': 'error' },
  },
]
