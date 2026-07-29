# CLAUDE.md

Guia para desenvolvimento assistido neste repositório.

## O que é

Aplicação **Streamlit + Selenium** que automatiza a abertura de chamados de troca de postes no **OTRS/Znuny** das empresas **OnNet** e **Sempre** (provedores em Minas Gerais). Não há acesso a API REST nem ao backend Perl do OTRS — a automação dirige a **interface web** do OTRS via cliques/teclas simuladas. Portanto, a robustez depende de seletores CSS e da ordem de itens em dropdowns; mudanças na UI do OTRS podem quebrar o robô.

## Arquitetura (arquivo único: `app.py`)

`app.py` é um monólito organizado em seções numeradas:

- **0. Config, logging e auxiliares** — carregamento de `.env`, logging, carga de `cidades.json`, `validar_dados()`, bloqueio do painel admin, camada de histórico SQLite.
- **1. `ConfigManager`** — lê/grava o `.env`.
- **2. `OTRSRobot`** — o robô Selenium. `executar(dados)` faz o fluxo completo e retorna `(sucesso, chamado_pai, chamado_filho)`. `consultar_status_chamados(numeros)` lê o estado atual dos chamados (**somente leitura**) e retorna `{numero: texto_do_estado}`.
- **`EvolutionWhatsApp` / `notificar_supervisor_whatsapp()`** — notificação opcional por WhatsApp (Evolution GO) após um chamado criado com sucesso. Best-effort: nunca afeta o resultado da automação.
- **3. Interface Streamlit** — 4 abas: **Formulário de Solicitação**, **Histórico**, **Parâmetros do .env**, **Changelog**.

Dados de apoio:
- `cidades.json` — mapa `empresa → { cidade → regional }`. Editar aqui (não no código) para adicionar/remover cidades.
- `logs/historico.db` — SQLite com os chamados abertos (data, assunto, chamado pai/filho e o status de cada um). Fica em `logs/` de propósito, pois essa pasta é volume persistente no Docker. O schema evolui por `ALTER TABLE` condicional em `_conexao_historico()` — para acrescentar coluna, basta declará-la em `_COLUNAS_STATUS`; nunca recrie a tabela, há dados de produção nela.

## Como rodar / testar

```bash
pip install -r requirements.txt
streamlit run app.py           # usa .env local
python -m py_compile app.py     # checagem rápida de sintaxe
```

Para verificação de UI use o preview do Streamlit e cheque o campo pelo `aria-label`.

## Convenções importantes (aprendidas na prática)

1. **Fuso horário**: sempre use o helper `agora_br()` (UTC-3 fixo) para qualquer hora exibida ao usuário ou gravada. `datetime.now()` puro devolve UTC no container e mostra 3h a mais.
2. **Logging**: o **logger raiz deve ficar em `INFO`**, mesmo com `MODO_DEBUG=True` — só o logger da aplicação sobe para DEBUG. Colocar o root em DEBUG liga o log HTTP verboso do Selenium/urllib3 e **já lotou o disco do servidor** (ver `discovery-notes.md`). O handler é `RotatingFileHandler` (teto 20MB) — não troque por `FileHandler` simples.
3. **Widgets Streamlit com `key`**: campos que precisam sobreviver a reruns (ex. Horário) ou ser limpos no reset usam `key` **versionada** (`{nome}_{_form_versao}`). Só apagar do `session_state` não força o valor padrão de volta — é preciso trocar a versão da key.
4. **Compatibilidade com Znuny**: não alterar a lógica de estados/transições/permissões nem a ordem de navegação dos dropdowns sem testar de ponta a ponta — o robô depende de contagens de setas (`num_setas`) e da ordem dos itens.
5. **Segredos**: `.env` e `.painel_lockout.json` estão no `.gitignore`. Nunca versione credenciais.
6. **Consulta de status é somente leitura**: `consultar_status_chamados()` só abre o `AgentTicketZoom` e lê o selo `span.Value.pill[class*="StateID-"]`. Não alterar isso para escrever nada no chamado. A classificação Aberto/Fechado usa o **texto** do estado, não o `StateID` — os estados do Znuny são configuráveis por instalação.
7. **Não existe API REST disponível no OTRS**: o GenericInterface do Znuny não tem web service configurado, e a doc `znuny-dev-api` é da API Perl interna (só roda dentro do servidor). Ver `discovery-notes.md` §6 antes de propor "usar a API".
8. **WhatsApp é sempre best-effort**: `notificar_supervisor_whatsapp()` precisa continuar com `try/except Exception` amplo e nunca pode propagar erro para quem chama — o chamado já foi criado com sucesso antes dela ser chamada, e uma falha de rede/API não pode reverter esse resultado. O campo `url` de `/send/media` na Evolution GO é **base64 puro**, sem prefixo `data:<mime>;base64,` (com prefixo ela responde 400).

## Deploy (produção)

Servidor **ZimaOS** (CasaOS) em `10.10.10.10`, pasta `/DATA/AppData/otrs-bot/`. Container `otrs_streamlit_app` (imagem `cimg/python:3.11-browsers`) na porta **4500**.

> ⚠️ **Drift de infra**: o `Dockerfile` do repo (`python:3.11-slim`, porta 4000) **não** é o que roda em produção — o container real foi criado pelo Portainer/CasaOS via `docker-compose.yml` (porta 4500, imagem `cimg`). Um `docker compose build` produziria uma imagem diferente da que está no ar.

Processo de deploy que funciona (sem rebuild):
1. Backup do `app.py` remoto (`.bak-<motivo>-<timestamp>`).
2. Enviar arquivos para `/DATA/AppData/otrs-bot/` e `docker cp` para dentro do container.
3. `docker restart otrs_streamlit_app`.
4. Verificar: `curl localhost:4500` (HTTP 200), logs sem `traceback`/`no space`.

Antes de qualquer deploy, faça `df -h /DATA` — o disco já encheu por causa de log verboso.
