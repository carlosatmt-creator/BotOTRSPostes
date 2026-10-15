---
description: Retrato somente-leitura do estado de produção na VPS (saúde, containers, fila, últimas execuções)
---

Tire um retrato do estado de produção antes de concluir qualquer coisa sobre o
sistema:

```bash
bash scripts/producao.sh
```

**Não altera nada.** Só lê.

## O que olhar, em ordem

1. **`ok` e `problemas`.** O `/api/saude` responde 503 com o motivo no CORPO —
   e o Kuma não repassa o corpo, então ler aqui é a única forma de saber qual
   das seis causas disparou (disco, executor sem sinal, fila travada, execução
   que falhou, backup atrasado, chamado criado sem avisar ninguém).
2. **`executor: sinal ha Ns`.** Acima de 420s o executor está mudo, e aí nada
   dispara. Container "Up" não prova isso — o processo pode estar travado.
3. **Últimas execuções.** `resultado OK` com `atraso 0min` é o normal.
   - `FALHOU (adiado)` **não é erro**: é a trava de automação ocupada, e o
     executor adiando em vez de perder o chamado (convenção 17). Ele tenta de
     novo no ciclo seguinte, 15s depois. Se você mesmo rodou alguma medição ou
     sondagem que pega a trava, é provavelmente a sua.
   - `FALHOU` sem "adiado" significa **chamado não aberto** — alguém precisa
     abrir à mão antes da obra. Veja a data da obra do agendamento.
4. **Agendamentos pendentes.** A data da obra é o prazo real, não a de
   execução.

## Pegadinha que o script resolve por você

A API da VPS **não publica porta nenhuma** — `curl localhost:4600` lá devolve
`000`, e isso é desenho, não falha. Quem fala com ela de fora do compose usa o
IP do bridge, e esse IP **muda a cada recreate**: o script o resolve na hora,
toda vez. Guardá-lo em variável já foi defeito de verdade no `deploy.sh`.

O host e a chave são os mesmos do `deploy.sh`, e há teste exigindo que os dois
concordem — dois arquivos apontando para máquinas diferentes daria um retrato
tranquilizador da máquina errada.

## Se for mexer depois

Deploy é só por `scripts/deploy.sh`. Este comando não substitui o passo 7
daquele runbook: **abrir a página** continua obrigatório, porque o 200 não
prova que a tela renderiza.
