# SPEC — BotOTRSPostes

**Especificação Técnica e Arquitetura**

## 1. Visão geral

Núcleo Python (`core/`) servido por três processos:
- **Interface**: React (`web/`), servido por `web_server.py` na porta 4500, que faz proxy para a API.
- **API**: FastAPI (`api.py`) em `127.0.0.1:4600` — só grava pedidos, nunca aciona o robô.
- **Executor**: `executor_main.py`, o único processo que abre navegador.
- **Automação**: Selenium WebDriver dirigindo Chrome headless contra a UI do OTRS/Znuny.
- **Persistência local**: SQLite (`logs/historico.db`) e arquivo `.env`.

```
┌──────────────┐  /api   ┌──────────────┐
│  React (4500)│ ──────► │ web_server   │ ──► API (127.0.0.1:4600)
└──────────────┘         └──────────────┘          │ grava agendamento
                                                   ▼
                                       logs/historico.db (SQLite)
                                                   │ reivindica
                                                   ▼
        ┌───────────────┐   Selenium    ┌──────────────┐
        │  OTRSRobot     │ ────────────► │  OTRS/Znuny  │
        │  .executar()   │ ◄──────────── │   (web UI)   │
        └────────────────┘   nº pai/filho└──────────────┘
              (executor_main.py)
```

## 2. Componentes

### 2.1 `ConfigManager`
Lê e grava o `.env` preservando comentários/linhas. Chaves: `USUARIO`, `SENHA`, `SENHA_PAINEL_ADMIN`, `URL_SISTEMA`, `MODO_HEADLESS`, `MODO_DEBUG`, `TIMEOUT_PADRAO/LOGIN/NAVEGACAO`, `TIMEOUT_PAGE_LOAD/SCRIPT` (protocolo do Selenium, não de elemento — v1.40.0), `NUMERO_TENTATIVAS`, `DELAY_ENTRE_TENTATIVAS`.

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

### 2.4 Consulta de status dos chamados (somente leitura)
- `OTRSRobot.consultar_status_chamados(numeros) -> {numero: texto_estado}`.
- Abre `index.pl?Action=AgentTicketZoom;TicketNumber=<num>` e lê o selo `span.Value.pill[class*="StateID-"]`.
- `classificar_estado_otrs(texto)` converte para **Aberto/Fechado/Desconhecido** usando o texto (prefixos `fechado`/`closed`/`mesclado`/`merged`/`removido`/`cancelad` ⇒ Fechado; o resto ⇒ Aberto). O `StateID` numérico **não** é usado como critério porque os estados do Znuny são configuráveis por instalação.
- Falha em um chamado (inexistente, sem permissão, tela diferente) é registrada no log e **não** aborta a atualização dos demais.
- Por padrão só consulta chamados que ainda não constam como Fechado.

### 2.5 Bloqueio do painel admin
- Persistido em `.painel_lockout.json` (resiste a F5/restart). `LOCKOUT_MAX_TENTATIVAS=5`, `LOCKOUT_DURACAO_MINUTOS=15`.

### 2.6 Notificação via WhatsApp (Evolution GO, experimental)
- Checkbox "Enviar chamado via Whatsapp" na aba de solicitação; opt-in por chamado, não é o padrão.
- `EvolutionWhatsApp` — cliente HTTP mínimo (`requests`), timeout `(5, 20)` em toda chamada:
  - `enviar_texto(numero, texto)` → `POST /send/text`.
  - `enviar_imagem(numero, caminho, legenda)` → `POST /send/media` com `type: "image"` e o campo `url` contendo **base64 puro** (sem prefixo `data:<mime>;base64,` — confirmado por teste real; com prefixo a API retorna `400 invalid base64 encoding`).
- Autenticação: header `apikey` com o **token da instância** (`EVOLUTION_API_KEY`), não a `GLOBAL_API_KEY` do container (essa é só para rotas administrativas como `/instance/all`).
- Rotas da API **não** seguem o padrão do Evolution Node (`/message/sendText/{instance}`); a Evolution GO usa `/send/text` e `/send/media`, sem o nome da instância na URL — ela é resolvida pelo token.
- `notificar_supervisor_whatsapp()` é o orquestrador **best-effort**: `try/except Exception` amplo, nunca propaga falha — a criação do chamado já foi confirmada como sucesso antes desta função ser chamada, e uma falha de rede/API não pode reverter isso.
- Disparo ocorre dentro de `if sucesso:`, **antes** da limpeza de `temp_uploads/` (as imagens precisam existir em disco no momento do envio).
- Mensagem de texto: saudação calculada por `saudacao_por_horario()` (06–12h Bom dia, 12–18h Boa tarde, 18–06h Boa noite) + dados do chamado + link montado a partir de `OTRS_URL_CHAMADO` (usa o **chamado filho**).
- Envia no máximo **1 imagem** (a primeira anexada), com legenda `Anexo {chamado filho}`.
- Desativado automaticamente (com aviso no log, sem erro) se `WHATSAPP_DESTINO` ou `EVOLUTION_API_KEY` estiverem vazios no `.env`.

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
| WhatsApp é best-effort, nunca propaga exceção | O aviso é um "extra"; falha nele não pode reverter um chamado que já foi criado com sucesso. |
| `url` em `/send/media` como base64 puro (sem `data:` prefix) | Confirmado por teste real contra a Evolution GO — com prefixo, ela responde `400 invalid base64 encoding`. |
| Autenticação por token de instância (`apikey`), não `GLOBAL_API_KEY` | A chave global só é aceita em rotas administrativas (`/instance/all`); rotas de mensagem exigem o token da instância específica. |

## 4. Configuração de execução

- **Local**: `uvicorn api:app --port 4600` + `npm run dev --prefix web`; Chrome baixado pelo `webdriver-manager`.
- **Servidor**: Chrome headless (`--headless=new --no-sandbox --disable-dev-shm-usage --disable-gpu`).

## 5. Deploy / Infra

- **Servidor**: ZimaOS (CasaOS) em `10.10.10.10`, pasta `/DATA/AppData/otrs-bot/` montada como `/app` no container.
- **Containers**: `otrs_web` (4500), `otrs_api` (127.0.0.1:4600) e `otrs_executor`, todos da imagem `otrsbot/py311-chromium:154`, `network_mode: host`. Cada `command` roda `pip install -r <requisitos>` a cada start — o **deploy** não tem build; a imagem é construída à parte, uma vez, pelo `Dockerfile` da raiz.
- **Fluxo de atualização**: backup do banco e dos arquivos → cópia para o bind mount → `docker restart`. O detalhe está no `CLAUDE.md`, que é a fonte de verdade.

## 6. Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Mudança na UI do OTRS quebra seletores/contagens de setas | Testar ponta a ponta a cada mudança; centralizar seletores. |
| Disco do servidor encher | Logging com rotação + `df -h /DATA` antes de deploy. |
| Credenciais vazarem | `.env` no `.gitignore`; painel admin protegido. |
| Rebuild acidental trocar a imagem que funciona | Deploy por `docker cp`+`restart`, nunca `compose build` sem intenção. |
