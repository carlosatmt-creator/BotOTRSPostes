# DISCOVERY NOTES — BotOTRSPostes

Notas de investigação e descobertas feitas durante a evolução do projeto. Registradas para não serem redescobertas do zero.

## 1. Natureza do projeto

Apesar do nome "OTRS", **não há código Perl/backend do OTRS/Znuny aqui**. É um script Python (Streamlit + Selenium) que automatiza a **interface web** do OTRS. Consequência: a robustez depende inteiramente de seletores CSS e da ordem de itens em dropdowns (contagens de setas). Mudanças na UI do OTRS podem quebrar o robô — não há API estável por trás.

## 2. Drift de infraestrutura (Portainer/CasaOS × Dockerfile) — RESOLVIDO na v1.26.0

O container que rodava em produção **não correspondia ao `Dockerfile` do projeto**:

| | Dockerfile (repo) | Container real (produção) |
|---|---|---|
| Imagem base | `python:3.11-slim` + Chrome via apt | `cimg/python:3.11-browsers` |
| Porta | 4000 | **4500** |
| Origem | build do Dockerfile | `docker-compose.yml` gerado pelo CasaOS/Portainer |

O container real usa `network_mode: host`, monta `/DATA/AppData/otrs-bot:/app` e roda `pip install -r requirements.txt && streamlit run ... --server.port=4500` no `command`. **Um `docker compose build` produziria uma imagem diferente da que funciona.** Por isso todos os deploys sempre foram cópia de arquivo + `docker restart`, sem rebuild.

**Correção (v1.26.0)**: o `Dockerfile` foi removido — descrevia um build que ninguém usava, e o compose nem tem `build:` (usa `image:` com `pull_policy: never`). O `docker-compose.yml` do repo passou a declarar os **três** serviços.

### O que a inspeção revelou de mais grave que o Dockerfile

Só `otrs_streamlit_app` é gerenciado por compose (projeto `otrsbot`, serviço `main_app`). **`otrs_executor` e `otrs_api` foram criados com `docker run` e não têm rótulo de compose nenhum** — `docker compose ps` lista um container só. Ou seja: os dois containers que abrem os chamados e servem a API não existiam em arquivo nenhum; se sumissem, o comando exato para recriá-los só existia dentro do próprio container em execução.

Agora estão declarados. Para adotá-los de fato (o arquivo sozinho não muda o que roda), pare e remova só os dois — todo o estado vive no bind mount, então nada se perde — e suba de novo:

```bash
docker stop otrs_executor otrs_api && docker rm otrs_executor otrs_api && docker compose up -d
```

Enquanto isso não for feito, `docker compose up -d` falha com *"container name already in use"* nos dois.

## 3. Incidente: disco do servidor 100% cheio

**Sintoma**: erros `OSError: [Errno 28] No space left on device`; `historico.db` gravado com 0 bytes.

**Causa raiz**: com `MODO_DEBUG=True`, o código colocava o **logger raiz** em `DEBUG`, o que também ligava o log HTTP ultra-verboso do Selenium/urllib3. Dois arquivos em `logs/` cresceram para **18,5 GB** e **7,3 GB**, enchendo o disco de 457 GB do ZimaOS — que é **compartilhado** com muitos outros serviços (Jellyfin, n8n, etc.), derrubando mais do que só o bot.

**Correção**: root logger em `INFO`; libs ruidosas em `WARNING`; `RotatingFileHandler` (20MB, 3 backups). Logs gigantes removidos após `docker stop` (para não apagar arquivo sendo escrito).

**Lição**: `df -h /DATA` cedo em qualquer investigação — disco cheio se disfarça de "qualquer outro" bug (escritas falhando silenciosamente).

## 4. Bug do campo Horário

**Sintoma**: o horário gravado no chamado do OTRS não era o digitado — vinha a hora de "agora".

**Causa**: o valor padrão do `st.text_input` era `datetime.now()`, recalculado a cada rerun do Streamlit. Sem `key` fixa, o widget era tratado como novo a cada interação e o texto digitado era descartado.

**Descoberta importante**: só apagar a `key` do `session_state` **não** força o valor padrão de volta (o id do elemento no frontend permanece). A solução que funciona é **versionar a `key`** (`{nome}_{_form_versao}`) — reproduzido e confirmado no preview.

## 5. Bug de fuso horário

O container roda em **UTC**; Brasília é **UTC-3** (sem horário de verão desde 2019). A hora exibida/gravada saía 3h à frente (14:16 → 17:16). Corrigido com `agora_br()` (fuso fixo UTC-3) em todos os pontos voltados ao usuário.

## 6. A API do Znuny **não** serve para este caso (investigado em 27/07/2026)

Avaliamos usar a API do Znuny para ler o status dos chamados em vez de raspar a tela. Conclusão: **não é viável hoje**, por dois motivos independentes:

1. **A documentação em `doc.znuny.org/znuny-dev-api/` é da API Perl interna** (`Kernel::System::*`) — módulos que só podem ser chamados por código rodando **dentro** do servidor Znuny. Não são endpoints HTTP; um cliente Python externo não consegue usá-los.
2. **O GenericInterface (que seria a via REST/SOAP) não tem web service configurado.** Todos os nomes usuais retornam 404:
   `GenericTicketConnectorREST`, `GenericTicketConnector`, `TicketConnector`, `Ticket`, `REST`.
   Um web service precisa ser criado por um admin do OTRS em *Admin → Web Services*, expondo operações como `TicketGet`/`TicketSearch` — é configuração no lado do OTRS, não algo que se resolva no código deste projeto.

**Se um dia houver acesso admin ao OTRS**, criar esse web service seria bem melhor que raspar a tela: uma chamada `TicketGet` retorna o estado direto, sem abrir navegador. Ficaria como refactor natural de `OTRSRobot.consultar_status_chamados()`.

Descoberta de caminho relevante: a instância roda em **`/znuny/index.pl`**, não em `/otrs/`. O path `/otrs/` serve arquivos `.pl` como **texto** (código-fonte do OTRS/Znuny, que é GPL público — não vaza segredo). Confirmado que `Kernel/Config.pm` e `ZZZAAuto.pm` retornam **404**, ou seja, **sem exposição de credenciais**. Ainda assim, é uma cópia estática obsoleta que idealmente deveria ser removida do servidor web.

### Como o status é lido hoje
- `AgentTicketZoom` aceita o número do chamado direto na URL: `index.pl?Action=AgentTicketZoom;TicketNumber=<num>`.
- O estado fica num selo: `span.Value.pill` com classe `StateID-<n>`. Valores confirmados na instância: `StateID-1` = *"novo"*, `StateID-2` = *"fechado com êxito"*.
- A classificação Aberto/Fechado é feita **pelo texto**, não pelo `StateID` — os estados do Znuny são configuráveis por instalação, então o ID numérico não é confiável entre ambientes. Estado desconhecido é tratado como **Aberto** (padrão seguro para uma tela de "o que falta resolver").

## 7. Higiene do repositório

A pasta de trabalho acumulou arquivos de **outras sessões** que não pertencem ao bot (`CTOs Mana.xlsx`, `fotos_ctos/` com dezenas de fotos). Foram excluídos via `.gitignore` para não poluir o repositório. O `.env` (senhas reais do OTRS e do painel admin) e o `.painel_lockout.json` também estão no `.gitignore` e nunca são versionados.

## 8. Sobre o histórico de commits deste repositório

Os commits `v1.0.0`→`v1.4.0` foram reconstruídos a partir de **snapshots reais** do `app.py` preservados como backups no servidor de produção (`app.py.bak-*`), em ordem cronológica pelos timestamps reais dos deploys. Não é uma história fabricada: cada commit é um estado que efetivamente rodou em produção. A partir do commit de documentação, as datas são as reais da publicação no GitHub.

## 9. Viabilidade ARM64 (Oracle Cloud) — testado em 02/08/2026

Motivação: avaliar migrar o bot para a VPS Oracle free tier (Ampere, 4 núcleos ARM).

**O risco real era o navegador.** O Google **não publica build do Chrome para ARM64 Linux**, e o `webdriver_manager` (Chrome for Testing) também não tem driver ARM. Sem navegador, não há robô.

### Primeiro teste: emulação — resultado enganoso

A primeira tentativa foi emular ARM no servidor x86 via QEMU (`tonistiigi/binfmt` + `--platform linux/arm64`). O `binfmt_misc` **não vinha montado no ZimaOS** e precisou ser montado à mão.

Resultado: o **ChromeDriver rodou** (`/status` → `ready: true`, `arch: aarch64`), mas o **Chromium abortava com SIGABRT** (exit 134), e o Selenium reportava `session deleted as the browser has closed the connection`.

**Esse resultado era falso-negativo.** O QEMU em modo usuário é conhecido por não dar conta do Chromium, que é pesadamente multithread. A emulação não serve para decidir isso — só o hardware real serve.

### Segundo teste: hardware ARM real — passou inteiro

Na VPS Oracle (Ampere Neoverse-N1, Ubuntu 24.04, `aarch64`), em container Debian bookworm, o **fluxo completo do robô passou**:

| Etapa | ARM (Ampere N1) | x86 (servidor atual) |
|---|---|---|
| Abrir Chromium headless | 0,5s | 0,2s |
| Login no OTRS | 9,5s | 9,2s |
| Abrir formulário de chamado | 4,0s | 2,4s |
| 9 seletores críticos | todos presentes | todos presentes |
| Seleção de fila por nome (v1.7.0) | achou `CEMIG` entre 229 | idem |
| Editor rich-text (iframe) | escreveu OK | escreveu OK |
| Logout | OK | OK |

Chromium 151 + ChromeDriver 151 nos dois lados, instalados por `apt install chromium chromium-driver` — **versões pareadas por construção**, o que é uma vantagem sobre o `webdriver_manager`.

Só o tempo de abrir o navegador (0,5s × 0,2s) é sinal limpo de CPU; login e formulário misturam rede (a VPS está em São Paulo, o servidor na rede local). O ARM é ~2x mais lento para subir o browser, o que é irrelevante num fluxo de 2-3 minutos.

### O que ficou pendente para uma migração de fato

1. **Evolution GO (WhatsApp) vive no ZimaOS**, em `127.0.0.1:4100`. Mover o bot para a VPS quebra essa chamada. Ou a Evolution migra junto (e o número precisa ser repareado), ou é preciso um túnel — que traz de volta a dependência da rede local.
2. **A VPS não está ociosa**: já roda 7 containers (portão/MQTT, sistema financeiro, PocketBase, Uptime Kuma, Portainer), com load ~1,8 de 4 núcleos. Um Chrome headless é guloso e vai concorrer.
3. A favor: 23GB de RAM (20GB livres), IP público (dispensa o túnel Cloudflare), e já tem Docker/Portainer/CasaOS.
