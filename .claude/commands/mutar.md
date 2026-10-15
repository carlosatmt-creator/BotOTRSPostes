---
description: Prova por mutação — quebra o código de propósito e exige que um teste fique vermelho
---

Prove por **mutação** que os testes que acabamos de escrever (ou os que cobrem
`$ARGUMENTS`) realmente exigem o comportamento. Neste projeto, *"passou" não é
evidência*: um teste só prova alguma coisa depois que se mutila a linha que ele
deveria proteger e ele acusa.

## Como fazer

1. Identifique, para cada proteção nova, **a linha exata que a implementa** e o
   **teste** que deveria pegá-la caso ela caia. Uma mutação por proteção.

2. Escreva as mutações num JSON temporário — use o diretório de scratchpad
   desta sessão, nunca o repositório:

   ```json
   [
     {
       "nome": "o executor para de passar o conjunto",
       "arquivo": "core/executor.py",
       "de": "            precisam_ticket_id=numeros_sem_ticket_id())",
       "para": ")",
       "teste": "tests/test_status_periodico.py::test_o_executor_diz_ao_robo"
     }
   ]
   ```

   `de` tem de aparecer **exatamente uma vez** no arquivo — inclua indentação
   e contexto suficiente para isso. O script recusa alvo ambíguo em vez de
   mutar o lugar errado.

3. Rode:

   ```bash
   .venv/Scripts/python.exe scripts/mutar.py <caminho-do-json>
   ```

4. **Todo VERDE é um achado, não um detalhe.** O código foi quebrado e nenhum
   teste reclamou. Antes de mexer no teste, descubra qual dos três casos é:

   - **O teste não exige o comportamento.** Corrija o teste e rode de novo.
     Foi assim que se descobriu que a fiação executor→robô da v1.54.0 não tinha
     asserção nenhuma: o dublê guardava o argumento e ninguém o exigia.
   - **A mutação é neutra de verdade** — outra camada absorve o efeito e o
     desfecho é idêntico. Então ela não vira teste fingido: declare
     `"pular": "<motivo>"` na entrada e escreva o motivo **no próprio teste**,
     como redundância deliberada.
   - **A linha mutada não faz o que você achava.** Acontece, e é o resultado
     mais valioso dos três.

5. Relate o veredito com os números: quantas mutações, quantos vermelhos,
   quantas puladas e por quê. Se alguma ficou verde e você corrigiu o teste,
   diga qual era o buraco — é a parte que ensina.

## O que o script garante por você

- **Restaura o arquivo byte a byte** em qualquer saída, e confere o md5 depois.
- **Recusa alvo que não aparece exatamente uma vez**, em vez de gravar um
  arquivo idêntico e reportar verde — que foi exatamente o erro que motivou
  este comando existir.
- Lê e grava com `newline=''`, porque metade dos arquivos aqui é CRLF.
- Decide por **exit code**, nunca por grep na saída do pytest.

Rode a suíte inteira depois, antes de commitar.
