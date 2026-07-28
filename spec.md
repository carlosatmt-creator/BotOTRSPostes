# SPEC — BotOTRSPostes

**Especificação Técnica e Arquitetura**

## 1. Visão geral

Monólito Python (`app.py`) que combina:
- **Frontend/servidor**: Streamlit (porta 4500 em produção).
- **Automação**: Selenium WebDriver dirigindo Chrome headless contra a UI do OTRS/Znuny.
- **Persistência local**: SQLite (`logs/historico.db`) e arquivo `.env`.

```
┌─────────────────────────────────────────────┐
│                Streamlit UI                  │
│  [Formulário]  [Histórico]  [Params .env]    │
└───────────────┬─────────────────────────────┘
                │ dados_input (dict)
                ▼
        ┌───────────────┐   Selenium    ┌──────────────┐
        │  OTRSRobot     │ ────────────► │  OTRS/Znuny  │
        │  .executar()   │ ◄──────────── │   (web UI)   │
        └───────┬────────┘   nº pai/filho└──────────────┘
                │
                ▼
     logs/historico.db (SQLite)
```

## 2. Componentes

### 2.1 `ConfigManager`
Lê e grava o `.env` preservando comentários/linhas. Chaves: `USUARIO`, `SENHA`, `SENHA_PAINEL_ADMIN`, `URL_SISTEMA`, `MODO_HEADLESS`, `MODO_DEBUG`, `TIMEOUT_PADRAO/LOGIN/NAVEGACAO`, `NUMERO_TENTATIVAS`, `DELAY_ENTRE_TENTATIVAS`.

### 2.2 `OTRSRobot`
- `executar(dados) -> (sucesso: bool, chamado_pai: str|None, chamado_filho: str|None)`
- Etapas: login → navegar para novo e-mail ticket → preencher campos dinâmicos (`selecionar_item` com contagem de setas) → assunto/corpo (iframe rich-text, fallback textarea) → upload → enviar (captura nº pai) → **Dividir** → confirmar split → fila do chamado filho (setas por regional) → campos do filho → enviar (captura nº filho).
- `selecionar_item()` é decorado com `@retry()` (tentativas/delay configuráveis).
- **Sensível à UI**: contagens de setas (`num_setas`, `mapa_setas_regionais`) e seletores CSS dependem da versão/ordem do OTRS.

### 2.3 Camada de histórico (SQLite)
- Tabela `chamados(id, data_criacao, assunto, chamado_pai, chamado_filho, status_pai, estado_pai, status_filho, estado_filho, status_verificado_em)`.
- `salvar_chamado_historico()`, `listar_chamados_historico()`, `atualizar_status_no_historico()`, `numeros_para_verificar()`.
- **Migração de schema**: `_conexao_historico()` roda `ALTER TABLE` condicional para cada coluna declarada em `_COLUNAS_STATUS` — idempotente e preserva os dados de produção.
- Banco em `logs/` (volume persistente no container).

### 2.5 Consulta de status dos chamados (somente leitura)
- `OTRSRobot.consultar_status_chamados(numeros) -> {numero: texto_estado}`.
- Abre `index.pl?Action=AgentTicketZoom;TicketNumber=<num>` e lê o selo `span.Value.pill[class*="StateID-"]`.
- `classificar_estado_otrs(texto)` converte para **Aberto/Fechado/Desconhecido** usando o texto (prefixos `fechado`/`closed`/`mesclado`/`merged`/`removido`/`cancelad` ⇒ Fechado; o resto ⇒ Aberto). O `StateID` numérico **não** é usado como critério porque os estados do Znuny são configuráveis por instalação.
- Falha em um chamado (inexistente, sem permissão, tela diferente) é registrada no log e **não** aborta a atualização dos demais.
- Por padrão só consulta chamados que ainda não constam como Fechado.

### 2.4 Bloqueio do painel admin
- Persistido em `.painel_lockout.json` (resiste a F5/restart). `LOCKOUT_MAX_TENTATIVAS=5`, `LOCKOUT_DURACAO_MINUTOS=15`.

## 3. Decisões técnicas relevantes

| Decisão | Motivo |
|---|---|
| Fuso fixo `UTC-3` via `agora_br()` | Container roda em UTC; sem isso a hora sai 3h à frente. |
| Logger raiz em `INFO`; libs em `WARNING` | DEBUG no root liga log HTTP do Selenium e enche o disco. |
| `RotatingFileHandler` (20MB, 3 backups) | Teto rígido contra log descontrolado. |
| `key` versionada nos widgets (`_form_versao`) | Reset do formulário e persistência do Horário entre reruns. |
| `st.cache_resource` no ChromeDriver | Evita rebaixar/rechecar o driver a cada execução. |
| Cidades em `cidades.json` | Manutenção sem mexer no código. |
| Nomes de upload via `uuid4` | Evita path traversal / caracteres estranhos. |
| Status lido por raspagem, não por API | O GenericInterface do Znuny não tem web service configurado (ver `discovery-notes.md` §6). |
| Classificar estado pelo texto, não pelo `StateID` | Os estados do Znuny são configuráveis por instalação; o ID não é portável. |

## 4. Configuração de execução

- **Local**: `streamlit run app.py`, Chrome baixado pelo `webdriver-manager`.
- **Servidor**: Chrome headless (`--headless=new --no-sandbox --disable-dev-shm-usage --disable-gpu`).

## 5. Deploy / Infra

- **Servidor**: ZimaOS (CasaOS) em `10.10.10.10`, pasta `/DATA/AppData/otrs-bot/` montada como `/app` no container.
- **Container**: `otrs_streamlit_app`, imagem `cimg/python:3.11-browsers`, `network_mode: host`, porta **4500**. O `command` roda `pip install -r requirements.txt` a cada start e sobe o Streamlit.
- **Drift conhecido**: o `Dockerfile` versionado (`python:3.11-slim`, porta 4000) **não** corresponde ao container real (criado via `docker-compose.yml`/CasaOS). O Dockerfile é legado; a fonte de verdade do deploy é o `docker-compose.yml`.
- **Fluxo de atualização**: backup do `app.py` → `docker cp` dos arquivos → `docker restart` (sem rebuild).

## 6. Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Mudança na UI do OTRS quebra seletores/contagens de setas | Testar ponta a ponta a cada mudança; centralizar seletores. |
| Disco do servidor encher | Logging com rotação + `df -h /DATA` antes de deploy. |
| Credenciais vazarem | `.env` no `.gitignore`; painel admin protegido. |
| Rebuild acidental trocar a imagem que funciona | Deploy por `docker cp`+`restart`, nunca `compose build` sem intenção. |
