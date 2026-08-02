# Testes

```bash
pip install -r requirements-dev.txt
python -m pytest
```

62 testes, ~1 segundo. **Nenhum encosta no OTRS nem em dados de produção.**

## Como o isolamento funciona

A fixture `app` (em `conftest.py`) redireciona, por teste, os quatro caminhos
que o código lê em tempo de chamada:

| Redirecionado | Para |
|---|---|
| `HISTORICO_DB_PATH` | banco SQLite novo em `tmp_path` |
| `AGENDAMENTOS_ANEXOS_DIR` | pasta temporária |
| `TEMP_UPLOADS_DIR` | pasta temporária |
| `AUTOMACAO_LOCK_FILE` | arquivo temporário |

A própria fixture verifica que nenhum caminho escapou para a pasta real — se
escapar, o teste falha ali, antes de tocar em dado de produção.

O robô Selenium nunca é instanciado de verdade: os testes do executor injetam
um dublê (`RoboDuble`) que só registra que foi chamado.

## Onde patchar

Duas armadilhas que os testes já cobrem:

- **Substitua o nome onde ele é USADO, não onde é definido.** `core.executor`
  importou `OTRSRobot` para o próprio namespace, então patchar `core.robo.OTRSRobot`
  não teria efeito nenhum. Daí a fixture `executor_mod`.
- **Caminhos: patche o módulo dono.** As funções leem o global do próprio módulo
  em tempo de chamada; o reexport em `core/__init__.py` guarda o valor original e
  não acompanha o monkeypatch. Daí as fixtures `anexos_dir` e `banco_mod`.

## Sem efeito colateral no import

Importar `core` não cria arquivo de log, não sobe thread e não apaga nada em
disco — o que só é verdade porque `configurar_logging()` e
`iniciar_executor_agendamentos()` são chamadas explícitas do ponto de entrada.

Antes da extração do `core/`, `import app` executava a interface inteira e subia
um executor apontando para o banco real. É por isso que a suíte roda em ~1s e
não precisa mais de variável de escape.

## O que está coberto

| Arquivo | Foco |
|---|---|
| `test_horario.py` | leitura do horário do texto livre da notificação |
| `test_agendamentos.py` | persistência, anexos, remarcação, cancelamento, migração |
| `test_executor.py` | política de atraso, chamado duplicado, recuperação, thread |

Os casos foram escritos a partir de comportamentos que já morderam na prática —
cada um tem um comentário dizendo por que existe. Vale ler antes de "simplificar"
algum deles.
