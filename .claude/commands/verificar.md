---
description: Roda os quatro portões (pytest, pyflakes, vitest, eslint) com as armadilhas já embutidas
---

Rode os quatro portões do projeto antes de commitar:

```bash
.venv/Scripts/python.exe scripts/verificar.py
```

Use `--back` para pular o front quando a mudança não o toca (pytest + pyflakes
só). O script devolve **exit 1** se qualquer portão reprovar.

## Como ler o resultado

- **Decida pelo exit code, não pela saída.** O `pytest.ini` suprime a linha de
  resumo, então `grep` em "passed" não prova nada aqui. O script já faz isso —
  não o envolva em pipe, porque `... | tail` devolveria o status do `tail`.
- **Reprovou?** Role até o portão que falhou: a saída real de cada ferramenta
  aparece inteira, acima do veredito.
- **`pyflakes` sai 1 em qualquer aviso** e não interpreta `# noqa`. Importar
  fixture de outro módulo de teste, por exemplo, vira "nome não usado" — a
  solução é a fixture ir para o `tests/conftest.py`.

## O que ele não faz, de propósito

**Não roda `npm run build`.** Build é empacotamento, não verificação, e
confundir os dois foi o engano da v1.50.2: um import nomeado que sumiu passou
nos testes e no build, gerou bundle, e só estouraria como `ReferenceError` no
clique de "Iniciar Automação". O `eslint` é quem pega isso, e por isso ele é
portão.

O build continua sendo passo do deploy (`npm run build --prefix web`), feito
quando o front muda e a versão é bumpada.

## Depois

Verde não é o fim. Se a mudança acrescentou proteção, prove com `/mutar`:
neste projeto *"passou" não é evidência até você quebrar o código de propósito*.
