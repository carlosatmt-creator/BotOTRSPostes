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

## `OTRS_BOT_SEM_EXECUTOR`

`app.py` é um monólito: `import app` executa o corpo do módulo, incluindo a
subida do executor de agendamentos. Sem proteção, rodar a suíte ligaria uma
thread apontando para o banco **real** — que abriria chamado no OTRS se
houvesse agendamento vencido.

Por isso o `conftest.py` define `OTRS_BOT_SEM_EXECUTOR=1` antes do import, e o
`app.py` respeita essa variável. Os testes que exercitam o executor chamam
`iniciar_executor_agendamentos.__wrapped__()` explicitamente.

Em produção a variável não existe e o executor sobe normalmente.

## Limitações conhecidas

Ainda por causa do monólito, `import app` executa também a interface Streamlit
em "bare mode" e roda a faxina de arranque (`limpar_logs_antigos`,
`limpar_uploads_antigos`) contra as pastas reais — ou seja, rodar os testes
apaga logs com mais de 30 dias e uploads órfãos com mais de 24h, exatamente
como um start normal do app faria. É inofensivo, mas não é ideal.

Isso some quando a lógica for extraída para um módulo sem Streamlit, momento em
que os testes passam a importar esse módulo em vez do `app`. O `conftest.py` foi
escrito para absorver essa mudança num ponto só.

## O que está coberto

| Arquivo | Foco |
|---|---|
| `test_horario.py` | leitura do horário do texto livre da notificação |
| `test_agendamentos.py` | persistência, anexos, remarcação, cancelamento, migração |
| `test_executor.py` | política de atraso, chamado duplicado, recuperação, thread |

Os casos foram escritos a partir de comportamentos que já morderam na prática —
cada um tem um comentário dizendo por que existe. Vale ler antes de "simplificar"
algum deles.
