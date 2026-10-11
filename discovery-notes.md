# DISCOVERY NOTES — BotOTRSPostes

Notas de investigação e descobertas feitas durante a evolução do projeto. Registradas para não serem redescobertas do zero.

## 1. Natureza do projeto

Apesar do nome "OTRS", **não há código Perl/backend do OTRS/Znuny aqui**. É uma aplicação Python (FastAPI + Selenium, com front em React) que automatiza a **interface web** do OTRS. Consequência: a robustez depende inteiramente de seletores CSS e da ordem de itens em dropdowns (contagens de setas). Mudanças na UI do OTRS podem quebrar o robô — não há API estável por trás.

## 2. Drift de infraestrutura (Portainer/CasaOS × Dockerfile) — RESOLVIDO na v1.26.0

O container que rodava em produção **não correspondia ao `Dockerfile` do projeto**:

| | Dockerfile (repo) | Container real (produção) |
|---|---|---|
| Imagem base | `python:3.11-slim` + Chrome via apt | `cimg/python:3.11-browsers` (até 09/10/2026; hoje é `otrsbot/py311-chromium`, ver §11) |
| Porta | 4000 | **4500** |
| Origem | build do Dockerfile | `docker-compose.yml` gerado pelo CasaOS/Portainer |

Os containers usam `network_mode: host`, montam `/DATA/AppData/otrs-bot:/app` e rodam `pip install -r <requisitos> && <comando>` no `command`, sem nada copiado para dentro da imagem. **Um `docker compose build` produziria uma imagem diferente da que funciona.** Por isso todos os deploys sempre foram cópia de arquivo + `docker restart`, sem rebuild.

**Correção (v1.26.0)**: o `Dockerfile` foi removido — descrevia um build que ninguém usava, e o compose nem tem `build:` (usa `image:` com `pull_policy: never`). O `docker-compose.yml` do repo passou a declarar os **três** serviços.

### O que a inspeção revelou de mais grave que o Dockerfile

Na época, **`otrs_executor` e `otrs_api` tinham sido criados com `docker run` e não tinham rótulo de compose nenhum** — `docker compose ps` listava um container só. Ou seja: os dois containers que abriam os chamados e serviam a API não existiam em arquivo nenhum; se sumissem, o comando exato para recriá-los só existia dentro do próprio container em execução. Corrigido na v1.26.0, quando o `docker-compose.yml` passou a declarar os três.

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

1. **Evolution GO (WhatsApp) vive no ZimaOS**, em `127.0.0.1:4100`. Mover o bot para a VPS quebra essa chamada. Ou a Evolution migra junto (e o número precisa ser repareado), ou é preciso um túnel — que traz de volta a dependência da rede local. **Se a Evolution migrar, reaplicar o `ALTER SYSTEM SET idle_session_timeout` no Postgres dela** — a correção do vazamento vive no volume, não no repositório, e sem ela o WhatsApp para sozinho em ~9 dias (§10).
2. **A VPS não está ociosa**: já roda 7 containers (portão/MQTT, sistema financeiro, PocketBase, Uptime Kuma, Portainer), com load ~1,8 de 4 núcleos. Um Chrome headless é guloso e vai concorrer.
3. A favor: 23GB de RAM (20GB livres), IP público (dispensa o túnel Cloudflare), e já tem Docker/Portainer/CasaOS.

## 10. Incidente: WhatsApp parou de enviar — vazamento de conexões da Evolution GO (11/08/2026)

**Sintoma**: chamado criado normalmente no OTRS, mas `📲 WhatsApp: 0 de 2 destinatário(s) notificado(s)`, com `ReadTimeout` em `127.0.0.1:4100` depois de 20s por destinatário. O supervisor da obra não foi avisado. Último envio bem-sucedido: 08/08.

**Causa raiz**: **não é deste projeto** — é a Evolution GO vazando pools do Postgres. Cada tentativa de (re)conexão cria um `sqlstore` novo e o `sql.DB` abandonado nunca recebe `Close()`; as conexões ficam `idle` para sempre. Em 9 dias de uptime acumulou **99 ociosas** (a mais antiga com 8 dias e meio) e estourou o `max_connections=100` do Postgres. Sem banco, a Evolution não carrega a sessão do WhatsApp e todo envio falha com `pq: sorry, too many clients already` → `no active session found`.

Diagnóstico que separou as camadas: o HTTP dela respondia em **1 ms** (404 nas rotas inexistentes), então servidor web e rede (`network_mode: host`) estavam sãos — só o envio travava.

**Upstream não corrigiu**: [issue #106](https://github.com/evolution-foundation/evolution-go/issues/106) (aberta em 07/07) descreve exatamente este caso, [issue #109](https://github.com/evolution-foundation/evolution-go/issues/109) o sintoma, e há **cinco PRs abertas** com a mesma correção (#102, #117, #131, #142, #168), nenhuma mergeada. **Não adianta atualizar a imagem** (`evoapicloud/evolution-go:latest`).

**Correção** — em duas partes, porque uma não substitui a outra:

1. *Limpeza* das 99 já vazadas, com `pg_terminate_backend` sobre `client backend` ocioso há mais de 1h. Preferível a `docker restart evolution-go`: não mexe na sessão do WhatsApp, então não arrisca pedir QR.
2. *Prevenção*, que é o que impede a recorrência:

```sql
ALTER SYSTEM SET idle_session_timeout = '10min';  SELECT pg_reload_conf();
```

O vazamento continua existindo no código da Evolution, mas um pool abandonado fica ocioso **por definição** — então sempre cai nessa rede, e morre em 10 minutos em vez de acumular por 9 dias.

**Armadilha que custou tempo**: `idle_session_timeout` **não limpa o passado**. Ele arma o cronômetro quando a sessão *entra* em ocioso; as 99 já estavam paradas, bloqueadas esperando um comando que nunca viria, e nunca reexecutariam esse trecho. Ficaram intactas 13 minutos depois de a opção estar valendo. Por isso o passo 1 é obrigatório, não opcional.

**Onde a correção mora, e por que isso é um risco**: em `postgresql.auto.conf`, dentro do bind mount `/DATA/AppData/evolution-go/postgres_data` — **fora deste repositório**. Sobrevive a restart do container, mas **não** a recriar o volume nem à migração para a VPS (§9). Ao migrar, reaplicar o `ALTER SYSTEM` é passo obrigatório, senão o WhatsApp para de novo depois de ~9 dias, com o sintoma mais confuso possível: tudo parece certo.

**Lição para este projeto**: o `notificar_supervisor_whatsapp()` é best-effort e segurou como devia — o chamado foi criado, `ultimo_erro` ficou `None`, nada foi revertido (convenção 12 do `CLAUDE.md`). Mas a falha ficou **só no log**: cada destinatário já é gravado em `notificacoes_enviadas` com `sucesso=0` e o erro, e ninguém lê essa tabela. "Chamado criado e ninguém avisado" é um desfecho ruim que hoje não dispara alarme nenhum — candidato natural a virar problema de saúde em `core/saude.py`, como falha de execução e backup atrasado viraram na v1.39.0.

## 11. Migração para o VPS ARM — o plano vive em `docs/migracao-vps.md` (09/10/2026)

Levantamento em cinco frentes com verificação adversarial dos bloqueios. 29
levantados, 11 verificados, **nenhum sobreviveu como "impede"**. O plano, os
riscos de cutover e o que ficou por verificar estão em **`docs/migracao-vps.md`**.

Duas correções que pertencem a este arquivo, porque desmentem o que está escrito
acima e no `CLAUDE.md`:

- **A imagem `cimg/python:3.11-browsers` NÃO traz chromedriver.** Medido no
  container de produção em 09/10: `which chromedriver` → *not found*; o driver
  real vem do `webdriver_manager` (`/root/.wdm/.../145.0.7632.117/`), enquanto o
  Chrome da imagem é 145.0.7632.159. A frase "a imagem já vem com Chrome e
  chromedriver casados" é falsa desde sempre. Importa porque é justamente esse
  fallback que **morre em aarch64**: o Chrome for Testing não publica driver ARM.
- **O `Xvfb` está morto em produção.** O `entrypoint: /docker-entrypoint.sh` dos
  4 serviços só repete o default da imagem, e o que ele sobe (`Xvfb :99`) não
  aparece no `ps` do container — com `MODO_HEADLESS=True`, o robô nunca encosta
  no display. Remover as 4 chaves não perde nada em uso.

Sobre a §9: a viabilidade ARM continua valendo e **o Selenium não é o bloqueio**.
O que quebra no ARM é a imagem base, que é amd64-only — problema de empacotamento,
não de automação.

## 12. Rotação de segredos (11/10/2026)

Três segredos foram expostos em transcrições de sessões assistidas. Isto
registra o que foi rotacionado, como foi provado, e o que **ainda não foi**.

### Rotacionado e provado

`OTRS_API_TOKEN` e `OTRS_PAINEL_TOKEN`, nos **dois** hosts. Os valores novos
nasceram **dentro de cada servidor** (`secrets.token_urlsafe(32)`) e nunca
trafegaram pela máquina de quem disparou — mesma regra do `getpass` nos
scripts do projeto.

A prova não é "o sistema continuou de pé", é **o token antigo passou a ser
recusado**:

| | ZimaOS | VPS |
|---|---|---|
| token novo | 404 (aceito) | 404 |
| token **antigo** | **401** | **401** |
| token errado | 401 | 401 |
| `/api/saude` · portão do login | 200 · 401 | 200 · 401 |

O `404` é o sinal de "token aceito": a sonda é um `DELETE` num id
inexistente — rota de **escrita**, que exige o token, e **sem efeito
colateral**.

> **Armadilha medida aqui:** a primeira sonda usou `GET /agendamentos` e
> devolveu **200 com token errado**. Leitura na API é livre de propósito (é
> por isso que ela só escuta em `127.0.0.1`); só a escrita exige o token.
> Sonda de autenticação que usa rota de leitura não prova nada.

### O `OTRS_PAINEL_TOKEN` também foi provado — sem sessão nenhuma

Primeiro eu dei isto como "não verificável sem logar como o dono", porque as
rotas de `/config` exigem sessão com papel admin. **Estava errado**: quem exige
sessão é o PROXY (`web_server.py`), não a API. Batendo direto na 4600 com os
dois cabeçalhos, o token se prova sozinho:

| | ZimaOS | VPS |
|---|---|---|
| painel novo | 200 | 200 |
| painel **antigo** | **401** | **401** |
| sem o cabeçalho | 401 | 401 |

É a mesma assimetria que o `CLAUDE.md` já descreve para o login, vista do
outro lado: a API confia em quem chega porque ela só escuta em `127.0.0.1` e
quem filtra é o proxy. Para **testar** autenticação, isso é uma vantagem —
dá para exercitar o segredo sem encenar uma sessão.

Com os quatro valores provados, os `.env.bak-rotacao-*` foram apagados dos dois
servidores: eles guardavam o token antigo **e** a senha do OTRS.

### Pendente, e só o dono pode fazer

- ~~**Senha do `sudo` do ZimaOS**~~ — **trocada pelo dono em 11/10/2026.** O
  acesso por chave SSH não foi afetado (ele nunca dependeu da senha); só o
  `sudo` a pede. O `scripts/deploy.sh` passa a recebê-la por `ZIMAOS_SUDO` no
  ambiente ou a perguntar na hora — **nunca** volte a pô-la em arquivo.
- **Bot token do Telegram.** Exposto ao ler a árvore de acessibilidade do
  Kuma: a tela mascara (`bot****`), mas o `href` do link de teste carrega o
  token inteiro. Revogar no BotFather e atualizar as **quatro** notificações,
  que compartilham o mesmo token.

### O que não precisou de rotação

`SENHA_PAINEL_ADMIN` em texto puro já estava **vazio** no `.env` de produção —
só o `SENHA_PAINEL_ADMIN_HASH` (PBKDF2) existe, que é o desenho correto desde
a v1.42.0.
