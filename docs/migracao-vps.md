# Migração do bot para o VPS ARM — plano e medições

> **Estado: A OPERAÇÃO ESTÁ NA VPS desde 11/10/2026, 12:10.** Fases 0, 1, 2 e 3
> concluídas. `bototrs.mapfiber.com.br` repontado e servindo a VPS.
> Pendente: template do Kuma (cosmético) e o bot token do Telegram. Fases 1 a 4 pendentes.
> Documento vivo: cada fase concluída vira registro do que foi feito, não some.

## Por que

Duas quedas de internet no ZimaOS (Patos de Minas) em outubro/2026. O robô
depende da rede local para alcançar o OTRS, que é remoto — então queda de
internet em Patos vira chamado não aberto.

O candidato é a VPS Oracle free tier (`64.181.186.81`, Ampere aarch64, São
Paulo, IP público), já usada para provar a viabilidade ARM (§9 da
`discovery-notes.md`).

**O que a migração resolve:** o executor deixa de depender do link de Patos
para falar com o OTRS. Medido em 09/10: a VPS alcança
`atende.sempre.net.br/znuny/index.pl` em **0,38 s**.

**O que ela NÃO resolve sozinha:** o operador continua precisando da própria
internet para abrir o painel, e o WhatsApp continua dependendo do ZimaOS
enquanto a Evolution GO estiver lá. Ver Fase 3.

## O erro de premissa que este levantamento corrigiu

A primeira hipótese foi "a VPS é ARM, então primeiro é preciso tirar o
Selenium". **Está errada, e o próprio repositório já tinha a resposta.**

1. A §9 provou o fluxo COMPLETO do robô em hardware Ampere real (02/08/2026),
   com Chromium 151 + chromedriver 151 de `apt install`. Selenium não é
   bloqueio para ARM.
2. O que de fato quebra no ARM é a **imagem base**: `cimg/python:3.11-browsers`
   é amd64-only (manifest inspecionado em 09/10, da própria VPS).
3. Reescrever o `executar()` é a mudança mais arriscada do sistema e **não há
   fila de teste no OTRS** — validar significa criar chamado real numa fila que
   uma equipe de campo atende. Empilhar isso numa migração de servidor seria
   somar as duas maiores fontes de risco sem rede em nenhuma.

Tirar o Selenium continua valendo, pelos motivos de estabilidade medidos em
08/10 (ver "Fase 4"), mas é **depois** e por outro motivo.

## Medições de 09/10/2026 (método: leitura, nos dois servidores)

### A imagem cimg entrega menos do que se supunha

| Afirmação antiga | Medição |
|---|---|
| "a imagem já vem com Chrome e chromedriver casados" (`CLAUDE.md:138`, `spec.md:94`) | **FALSO.** `which chromedriver` no `otrs_executor` → *not found*. O driver real vem do `webdriver_manager`, em `/root/.wdm/drivers/chromedriver/linux64/145.0.7632.117/`, enquanto o Chrome da imagem é 145.0.7632.159 |
| o `entrypoint: /docker-entrypoint.sh` dos 4 serviços é necessário | É **redundância**: repete o `Config.Entrypoint` da própria imagem. E o que ele faz — subir `Xvfb :99` — está **morto**: `ps` no container mostra só `sh` e `python`, com `MODO_HEADLESS=True` |

Isso muda o peso da troca de imagem: no x86 o `webdriver_manager` é o caminho
real e funciona; no aarch64 o Chrome for Testing **não publica driver**, então
esse fallback morre e o `chromium`/`chromium-driver` do apt deixa de ser
otimização e passa a ser o único caminho.

### O que está pronto no destino

- `python:3.11-slim-bookworm` tem **arm64/v8** no manifest oficial.
- Debian **bookworm**-security publica `chromium` e `chromium-driver` para
  arm64 na mesma versão `154.0.8037.92-1~deb12u1`, e o driver declara
  `Depends: chromium (= mesma versão)` — pareamento garantido pelo apt, que é
  exatamente a vantagem que a convenção 18 descreve.
- Os binários caem em `/usr/bin/chromium` e `/usr/bin/chromedriver`, que são os
  caminhos que `core/robo.py` já procura. **`robo.py` não precisa mudar.**
- Nenhuma dependência Python fica sem wheel aarch64 cp311 (`pydantic-core`,
  `uvloop`, `httptools`, `watchfiles`, `pyyaml`, `greenlet`; o resto é
  `py3-none-any`).

**Precisa ser bookworm, não trixie:** o chromium 154 de bookworm depende de
`libasound2` (nome pré-`time_t64`); em trixie o pacote é `libasound2t64`.
Misturar suíte de imagem com suíte de repositório é como esse tipo de migração
quebra em silêncio meses depois.

### Estado da VPS (09/10)

| | ago/2026 | 09/10/2026 |
|---|---|---|
| load (4 núcleos) | 1,8 | **3,42** |
| containers | 7 | **11** |
| RAM livre | 20 GB | 14 GB |
| disco | — | 96 G, 72 G livres |

Já roda: `sistema-financeiro`, `pocketbase-prod`, `portainer`, `uptime-kuma`,
`gatekeeper_api`, `gatekeeper_web`, `mosquitto_broker`, `painel-auth`, `caddy`,
`gatekeeper_nodered`, `palworld`.

**A VPS já tem entrada pública em produção**: `caddy:2` v2.11.4 na 443, Let's
Encrypt por TLS-ALPN-01, servindo quatro hostnames, com `forward_auth
painel-auth:8080 /verify` já gateando Kuma, Portainer e CasaOS. Não é terreno
virgem.

### O túnel entre os dois servidores JÁ EXISTE

O ZimaOS roda `big-bear-wg-easy` (51820/udp) e a **VPS é peer**, `10.8.0.6/32`,
com handshake recente. Mas ele **não roteia `10.10.10.0/24`**, e `10.8.0.1:4100`
recusa conexão — o `10.8.0.1` vive dentro do container do wg-easy, não no host.

Alcançar a Evolution por ele é acrescentar `10.10.10.10/32` aos `AllowedIPs`
(e o encaminhamento no ZimaOS): **configuração, não infraestrutura nova**.

> ⚠️ **Não verificado de ponta a ponta.** Dois agentes mediram isso de ângulos
> diferentes e chegaram a leituras conciliáveis mas não idênticas. Nada no
> plano deve depender do túnel antes de um teste real de requisição.

## Os três riscos de cutover

Estes não são teóricos — cada um tem mecanismo confirmado no código e medição.

### 1. O watchdog ressuscita o executor que você acabou de parar

`scripts/otrs-watchdog.sh` (cópia viva em `/DATA/AppData/otrs-watchdog/`) tem
`ALVOS` incluindo `otrs_executor`, `INTERVALO=60`, e `esta_de_pe()` lê **apenas**
`{{.State.Running}}` — não distingue "caiu" de "desliguei para migrar".

Quem para o executor sem parar o watchdog antes ganha um **segundo executor de
volta em até 60 s**, contra o mesmo usuário do OTRS, com dois `historico.db` que
não se enxergam.

**`docker stop otrs-watchdog` é o PRIMEIRO comando da janela.** Nada vigia o
watchdog (exclusão deliberada, `CONTAINER_DO_PROPRIO_WATCHDOG`), então esse stop
fica.

### 2. Dois executores = chamado duplicado de verdade

`reivindicar_agendamento()` é um `UPDATE` condicional dentro de **um** arquivo
SQLite; `adquirir_lock_automacao()` é um `O_EXCL` em `LOG_DIR`. Dois hosts têm
dois bancos e dois `LOG_DIR`: as duas proteções valem zero.

Pior: `destravar_execucoes_interrompidas()` roda na subida do executor
(`core/executor.py:579`) e devolve todo `executando` para `pendente` — então um
agendamento em execução no instante da cópia **ressuscita** no VPS.

O próprio docstring já avisa: *"Vale porque só há um container do app"*.

**Cutover, nunca operação paralela.** Um `historico.db` vivo por instante.

### 3. Os caminhos `/app` estão dentro do banco

61 registros guardam `["/app/agendamentos_anexos/<uuid>.png"]` em
`arquivos_json`, e `core/executor.py:91` filtra por `os.path.isfile()` nessa
string literal.

Montar o código em qualquer lugar que não seja `/app` dentro do container faz o
anexo **desaparecer do chamado em silêncio** — não vira `AG_ERRO`, não vira
problema em `core/saude.py`, não vira 503, não vira WhatsApp. O chamado nasce
sem a foto da obra e ninguém fica sabendo.

O ponto de montagem **tem que continuar `/app`**, e isso passa de hábito a
invariante travada por teste (Fase 0, passo 4).

## O plano, na ordem

### Fase 0 — no ZimaOS, em x86, sem tocar na VPS

O objetivo é **isolar variáveis**. A migração trocaria arquitetura, navegador e
versão do Selenium de uma vez; a Fase 0 resolve duas delas no ambiente que já
funciona e onde o rollback é o `deploy.sh` de sempre.

1. **Dockerfile próprio**: `python:3.11-slim-bookworm` + `chromium` e
   `chromium-driver` pinados em `154.0.8037.92-1~deb12u1` + `fonts-liberation`.
   Sem `COPY` de código — o código continua vindo pelo bind mount.
2. **Remover as 4 chaves `entrypoint:`** do `docker-compose.yml`.
3. **Travar os requirements** nas versões de produção (`pip freeze` dos
   containers), em vez das faixas atuais.
4. **Teste de coerência**: para todo serviço do compose, destino do volume de
   código e `working_dir` são `/app`. Trava o invariante do risco 3.
5. **Corrigir as 4 afirmações falsas** sobre o par Chrome+driver
   (`CLAUDE.md:138`, `spec.md:94`, `discovery-notes.md:15`, comentário do
   compose).

Critério de pronto: um chamado real criado em produção, no x86, com a imagem
nova. **Aí metade do risco do ARM já morreu.**

#### Fase 0 — o que ficou pronto em 09/10/2026 (v1.52.0)

Escrita e verificada **no servidor**, não suposta. Falta só o deploy.

| passo | estado |
|---|---|
| 1. `Dockerfile` na raiz | feito, e **construído no ZimaOS**: Chromium 154.0.8037.92 + ChromeDriver 154.0.8037.92, par casado |
| 2. remover os 4 `entrypoint:` | feito |
| 3. travar requirements | feito — e a deriva foi medida ao vivo: a faixa antiga resolve **4.51.0**, produção roda **4.46.0** |
| 4. teste de coerência `/app` | feito, 4 testes, 6 mutações vermelhas |
| 5. corrigir as 4 afirmações falsas | feito (`CLAUDE.md`, `spec.md`, `discovery-notes.md`, workflow do CI) |
| extra: guarda no `deploy.sh` | feito — recusa subir se a imagem não existir no servidor |

Verificação num container descartável com a imagem nova:

```
obter_caminho_chromedriver() -> /usr/bin/chromedriver   (ramo do SISTEMA)
_primeiro_executavel(...)    -> /usr/bin/chromium       (binary_location definido)
selenium                     -> 4.46.0                  (o pin resolve)
Selenium subiu o navegador, carregou a tela de login REAL do OTRS
e achou o #User — o seletor exato que _fazer_login() usa.
```

**Armadilha descoberta aqui, registrada para não custar tempo de novo:**
`docker build` NÃO funciona no ZimaOS. O plugin existe em
`/usr/lib/docker/cli-plugins/docker-buildx` mas o CLI não o encontra, e o
config padrão `/DATA/.docker` não é gravável pelo usuário. O que funciona:

```bash
export DOCKER_CONFIG=/tmp/dockercfg && mkdir -p $DOCKER_CONFIG
/usr/lib/docker/cli-plugins/docker-buildx build --load -t otrsbot/py311-chromium:154 <dir>
```

**Para deployar a Fase 0:** a imagem já está construída no ZimaOS; é só rodar o
`scripts/deploy.sh`. Depois, **criar um chamado real** — o navegador mudou de
Chrome 145 para Chromium 154, e isso só se prova assim.

#### Três lições do deploy da Fase 0 — todas valem para o cutover

**1. `docker restart` NÃO troca a imagem.** O deploy da v1.52.0 passou nos sete
checks e anunciou "Pronto" com os quatro containers ainda na imagem antiga:
`restart` reusa o container existente, preso à imagem com que foi **criado**.
Nada denunciava, porque o código vem do bind mount e roda igual nas duas.

Consequência para a migração: **na VPS os containers nascem novos, então isso
não se repete lá** — mas o `deploy.sh` ganhou duas guardas (recriar no passo 6,
conferir no passo 7 com `morrer`) e elas valem para qualquer troca de imagem
futura, inclusive a da própria VPS se a tag mudar.

**2. O CLI do ZimaOS não acha nem `docker compose` nem `docker build`.** Os
plugins existem em `/usr/lib/docker/cli-plugins/` e o config padrão
`/DATA/.docker` não é gravável pelo usuário. O que funciona:

```bash
export DOCKER_CONFIG=/tmp/dockercfg-otrsbot && mkdir -p $DOCKER_CONFIG
/usr/lib/docker/cli-plugins/docker-compose -f <compose> up -d --force-recreate executor api web backup
/usr/lib/docker/cli-plugins/docker-buildx  build --load -t <tag> <dir>
```

**3. O túnel WireGuard NÃO alcança o host — agora verificado.** O aviso de
"não verificado de ponta a ponta" caiu, e a resposta é a desfavorável:

```
ping 10.8.0.1  -> 0% de perda, 7 ms
ssh  10.8.0.1  -> Connection refused
```

O `10.8.0.1` é o endereço **dentro do container do wg-easy**, não do host. O
túnel entrega pacote na rede, não nos serviços do ZimaOS. Isso **encarece a
Fase 3**: alcançar a Evolution por ele não é "acrescentar um AllowedIPs" —
falta o encaminhamento do container para o host. Tratar como peça a projetar,
não como configuração de uma linha.

Descoberto por acidente, do jeito mais útil: a VPN do notebook capturou a rota
da LAN e o deploy abortou no passo 1, limpo, sem tocar em nada. O servidor
estava perfeito o tempo todo — o VPS alcançava o túnel dele de São Paulo com
0% de perda. **O que caiu foi o acesso do operador**, que é o terceiro tipo de
queda e aquele em que a migração mais ajuda: com o painel atrás de um hostname
público, bastaria o 4G do celular.

#### Fase 0 fechada em 10/10/2026 — a prova

O critério era "um chamado real criado com a imagem nova". Vieram **dois pares**,
um deles sem ninguém olhando:

| agendamento | quando | pai / filho | tentativas |
|---|---|---|---|
| #138 (agendado, rodou sozinho) | 10/10 07:01 | `2026101062000066` / `...075` | 1 |
| #153 (teste manual) | 10/10 08:44 | `2026101062000119` / `...128` | 1 |

Log das duas execuções: **zero `WARNING`, zero `ERROR`**, fluxo inteiro —
login, pai, divisão do artigo, filho, "concluído de ponta a ponta". Primeira
tentativa nas duas.

**Metade do risco do ARM morreu aqui:** navegador e dependências já foram
trocados e provados em produção, no x86. A migração passa a ter **uma**
variável em vez de três.

##### Duas correções que a medição impôs

**Não ficou mais rápido.** Eu havia especulado que o fim do download do
`webdriver_manager` a cada arranque encurtaria a execução. Não encurtou:

```
imagem ANTIGA (cimg)         n=41   min=64s  mediana=71s  max=83s
imagem NOVA (Chromium 154)   n=2    min=64s  mediana=68s  max=68s
```

**O "2-4 min" que o `CLAUDE.md` afirmava nunca foi medido.** São ~70 s, e
sempre foram. O número foi corrigido onde é documentação viva (`CLAUDE.md`,
`api.py`, `core/banco.py`, `core/cidades.py`); no CHANGELOG fica como estava,
porque lá é registro histórico.

##### E isso enfraquece a Fase 4

Na análise de 08/10 eu estimei que, dos "2-4 min" de uma execução, ~45-50 s
seriam render do OTRS e **70 a 190 s** seriam sobrecarga do navegador — e usei
isso para projetar um ganho de 2-3x ao trocar o Selenium por HTTP.

Com o total real em ~70 s, essa decomposição não se sustenta: sobram ~20-25 s
de sobrecarga de navegador, não 70-190 s. **O argumento de velocidade para
largar o Selenium morreu nos dois caminhos** — na consulta de status (medido
em 08/10) e agora também na criação.

O que resta a favor da Fase 4 é **só estabilidade**: as 7 classes de falha que
somem (acoplamento Chrome↔driver, iframe do CKEditor, corrida do alerta,
sleeps fixos, Xvfb, sessão pendurada, timeouts de protocolo). É um argumento
legítimo e continua de pé — mas é o único, e deve ser pesado sozinho, sem o
ganho de tempo que eu havia somado a ele.

### Fase 1 — preparar a VPS, sem cortar nada

6. Construir a imagem em ARM (`buildx` já está lá); subir os 4 containers com
   **cópia** do banco e o **executor parado**.
7. **Entrada: não é construir, é REPONTAR.** A entrada pública já existe e
   funciona hoje — `https://bototrs.mapfiber.com.br` entra por um túnel
   Cloudflare **no próprio ZimaOS** (`big-bear-cloudflared-web`). Medido de
   fora em 10/10: HTTP 200, TLS válido, 0,14 s. Então o trabalho é subir um
   `cloudflared` na VPS com **token próprio** (nunca o do ZimaOS), validar
   num hostname de ensaio e só então mover o `bototrs`. O rollback é uma
   edição no painel da Cloudflare.

   > Isso também responde o "terceiro tipo de queda" (o acesso do operador):
   > ele **já tem remédio hoje**. Quando a VPN derrubou a rota da LAN em
   > 09/10, o painel seguiu alcançável pelo hostname — o que faltou foi
   > deixar de usar o IP. E pelo IP não dá para entrar mesmo: o cookie de
   > sessão é `Secure` e o navegador o descarta em `http://`.
8. **Trocar `network_mode: host` por `127.0.0.1:4500`.** Em LAN host network é
   inofensivo; num IP público é a forma exata do incidente da v1.41.3 —
   configuração correta num lugar, universal no outro.
9. **Kuma na própria VPS, com notificação NOVA.** ⚠️ `scripts/kuma_template.py`
   tem default `KUMA_NOTIFICACAO_ID=1`, e no Kuma da VPS o id 1 é
   `Alerta Roteador PMS01` — rodar `aplicar` lá sobrescreveria o alerta errado,
   e a conferência do próprio script não perceberia. Passar `KUMA_URL` e
   `KUMA_NOTIFICACAO_ID` explicitamente.
10. **Backup**: o `/dev/sda` da VPS é um **OCI Block Volume** (`lsblk -o MODEL`
    → `BlockVolume`), não um prato girando — a regra "outro disco físico" perde
    o sentido original. Recomendado: rotação local na VPS + **pull pelo ZimaOS
    por SSH**, mantendo a cópia fria nos 884 GB do HDD-Storage. O código não
    muda: `OTRS_BACKUP_DESTINO` já é variável.

#### Fase 1 — o que já está feito (10/10/2026)

**Passo 6 (imagem ARM): feito e verificado na VPS.**

```
uname -m     aarch64
Chromium     154.0.8037.92   ← versões IDÊNTICAS às do x86
ChromeDriver 154.0.8037.92
driver       /usr/bin/chromedriver     browser  /usr/bin/chromium
```

Smoke test do Selenium real, de São Paulo contra o OTRS: navegador sobe em
**1,5 s**, tela de login carrega em **0,7 s**, `#User` e `#Password` presentes,
fecha limpo.

As versões baterem com as do x86 **elimina o navegador como variável da
migração** — que era o objetivo inteiro da Fase 0. A migração vira "mesmo
software, CPU diferente".

**Passos 8 e 9 (exposição e topologia): escritos em `docker-compose.vps.yml`.**

Arquivo separado em vez de variáveis no de produção: os dois hosts diferem em
rede, caminho, destino de backup e em **quem pode executar** — coisas que não
viram `${VAR:-padrão}` sem o arquivo ficar ilegível. Os invariantes que não
podem divergir (destino `/app`, `working_dir`, imagem) passaram a ser exigidos
nos **dois** composes por teste.

| decisão | por quê |
|---|---|
| sem `network_mode: host` | em LAN é inofensivo; com IP público a única contenção seria a security list da Oracle — regra remota e invisível. É a forma exata do incidente da v1.41.3 |
| front publica em `127.0.0.1:4500` | quem expõe é o Caddy/cloudflared que já roda lá, com TLS |
| **API sem porta nenhuma** | existe só na rede interna do compose. Mais forte que o `127.0.0.1` do ZimaOS: não há porta para encostar nem por engano de firewall |
| `OTRS_API_INTERNA=http://otrs_api:4600` | sem host network, `127.0.0.1:4600` seria o próprio container do front. A variável já existia (`web_server.py:43`) — **zero linha de código muda** |
| **executor atrás de `profiles: ["cutover"]`** | ver abaixo |
| backup em disco local + pull pelo ZimaOS | `/media/HDD-Storage` não existe lá, e bind mount para caminho inexistente faz o Docker criar o diretório vazio e o backup gravar junto do dado, calado |

**O `profiles` do executor é a trava contra o risco nº 2.** Durante a Fase 1 o
executor do ZimaOS continua no ar; um `docker compose up -d` distraído na VPS
subiria o segundo. `profiles` transforma "lembre-se de não subir o executor"
em algo que o próprio comando respeita. Para subir no cutover, e só depois de
o do ZimaOS estar comprovadamente parado:

```bash
docker compose -f docker-compose.vps.yml --profile cutover up -d executor
```

Oito mutações no compose da VPS, todas vermelhas.

**Passo 6b (código + dados + segredos): feito em 10/10, com autorização explícita.**

Código do repositório (commit `41c9a92`, v1.52.2); dados e segredos do ZimaOS.
O banco veio por **`sqlite3.Connection.backup()`**, não `cp` — o executor do
ZimaOS estava rodando, e `cp` arrisca capturar o arquivo no meio de um
`reivindicar_agendamento()`. `integrity_check: ok`, md5 conferido nas duas
pontas (`e7f09457…`), contagens: chamados 205 · agendamentos 151 · usuarios 3
· sessoes 5 · notificacoes_enviadas 142.

> Esta cópia é **descartável**: no cutover o banco é copiado de novo, fresco.
> Nada feito pelo painel da VPS agora sobrevive — e não deve.

**Uma armadilha removida:** o `.env` de produção carrega
`OTRS_BOT_SEM_EXECUTOR=1`, que é **variável morta** desde a v1.34.0 (saiu com
o Streamlit; ninguém mais a lê). Num host novo ela *parece* um interruptor de
segurança, e alguém — inclusive eu — poderia ler "SEM_EXECUTOR=1" e concluir
que o executor da VPS está desligado por configuração. Está desligado pelo
`profiles`, não por ela. Removida da cópia da VPS. No ZimaOS ela segue inócua,
mas vale limpar.

**O que subiu, e o que ficou de fora de propósito:** `api` e `web`. O
`executor` não subiu (profiles) e o `backup` não foi iniciado.

```
otrs_web | otrsbot/py311-chromium:154 | Up      painel 127.0.0.1:4500  -> 200
otrs_api | otrsbot/py311-chromium:154 | Up      /api/historico s/ sessao -> 401
otrs_executor                 NAO EXISTE        127.0.0.1:4600 direto -> HTTP 000
bundle servido: v1.52.2                         load da VPS: 3.12 (era 3.28)
```

As três decisões do compose, provadas na prática e não no papel: o executor
não subiu, o portão recusa sem sessão, e **a API não tem porta alcançável nem
do próprio host**.

O `/api/saude` responde **503**, e pelos dois motivos certos: "o executor nunca
deu sinal de vida" e "nunca houve backup". São exatamente o estado que a Fase 1
pede — não defeitos.

**Falta na Fase 1:**

| passo | estado |
|---|---|
| 7. entrada pelo `cloudflared` | **tudo pronto menos o token** — serviço declarado, arquivo criado com permissão 600, falta uma linha |

##### Passo 7 — o que já está no lugar

`cloudflared:2026.10.0` (arm64 confirmado) declarado no `docker-compose.vps.yml`,
falando com o front pela rede **interna** (`http://otrs_web:4500`), não pelo
loopback do host.

**Por que túnel e não o Caddy que já roda lá:** o Caddy na 443 exporia o IP de
origem da mesma máquina que serve o GateKeeper, e o `caddy:2` de lá não tem o
módulo de rate limit (medido). O `POST /auth/login` é anônimo e gasta PBKDF2 de
200 mil iterações por tentativa — inclusive para usuário inexistente, que é a
defesa correta contra ataque de tempo. Numa máquina de 4 núcleos já em load 3,
isso é CPU de graça para quem quiser. O túnel resolve os dois: origem escondida
e rate limit na borda.

**O token não fica no compose**, que é versionado. Vive em
`/home/ubuntu/cloudflared-otrs.env` (600, já criado e vazio), passado por
`env_file` — deliberadamente, e não `environment:`: o `docker compose` lê
sozinho o `.env` do diretório do projeto, que aqui é o `.env` **da aplicação**,
com a senha do OTRS. Há teste travando isso, e a mutação confirma que ele acusa
tanto o token escrito no compose quanto o `env_file` removido.
| 9. Kuma próprio na VPS | **monitor criado**; falta a notificação, que precisa do bot token do Telegram |

##### Passo 9 — o monitor #5 (10/10/2026)

```
#5  OTRS Troca Postes — VPS
    https://bototrs-vps.mapfiber.com.br/api/saude
    120s · 2 retries · códigos aceitáveis 200-299
```

Os 120 s e 2 retries vêm do monitor do ZimaOS, e o motivo é o mesmo: um deploy
reinicia o container por ~40 s, e sem os retries **todo deploy viraria alarme
falso**.

**Por que o alvo é o hostname público, e não um endereço local.** O Kuma roda
em rede bridge e o front publica só em `127.0.0.1` — então, medido:

```
172.17.0.1:4500        -> 000     (o front não escuta ali, por decisão nossa)
otrs_web:4500          -> 000     (o Kuma está noutra rede)
hostname público       -> 503     (alcança, e devolve a resposta da aplicação)
```

É consequência direta da decisão de publicar só em loopback. O efeito colateral
é bom: o monitor passa a cobrir **o túnel também**, e se a Cloudflare cair, o
sistema está de fato inacessível para quem opera — o alarme não mente.

**O monitor fica vermelho até o cutover, e isso é verdade**: `/api/saude`
devolve 503 porque o executor está travado pelo `profiles`. Tentei pausá-lo e
a UI do Kuma não respondeu ao clique (o renderizador do navegador travou);
**não forcei**. É inofensivo porque **nenhuma notificação está anexada** — ele
não envia nada a ninguém. Vale pausar ou anexar a notificação quando for mexer
ali de novo.

**Falta, e precisa de você** (envolve o bot token do Telegram, que eu não leio):

1. No Kuma da VPS: **Configurações → Notificações → Configurar Notificação**,
   tipo Telegram, nome exatamente **`Alerta OTRS Postes`**. As três que já
   existem compartilham o mesmo bot token e o mesmo chat.
2. Editar o monitor #5 e marcar essa notificação.
3. Aplicar o template, **com o alvo explícito** — o guarda recusa sem isso:

```bash
KUMA_URL=https://up-vps1-carlos.duckdns.org KUMA_NOTIFICACAO_ID=<id da nova> KUMA_NOTIFICACAO_NOME="Alerta OTRS Postes" python scripts/kuma_template.py diff      # confira ANTES
```

Rode `diff` primeiro: ele é somente leitura e imprime `[alvo] notificação N:
'nome'`, que é como você confirma que o id é o certo antes de gravar.

##### Passo 9, o que mudou no código (10/10/2026)

O `scripts/kuma_template.py` confiava num comentário: *"só existe uma
notificação neste servidor"*. Verdade no ZimaOS, **falso na VPS** — lá há três
notificações do Telegram, todas para o mesmo chat, e o **id 1 é o "Alerta
Roteador PMS01"**. Rodar `aplicar` com o padrão sobrescreveria o template do
alerta do roteador com o do OTRS.

E a conferência que o script já fazia **não pegaria**: ela prova que o template
foi gravado e que os segredos sobreviveram, nunca que o alvo era o certo. O
estrago seria duplo e silencioso — o alerta do roteador passaria a explicar
causas de 503 que não são dele, e o do OTRS continuaria sem template. Ninguém
descobre até o dia em que um dos dois dispara.

A premissa virou **pré-condição checada** (`conferir_alvo`): com
`KUMA_NOTIFICACAO_NOME` o nome tem que bater; sem ele, só prossegue se houver
**uma** notificação no servidor — exatamente a condição sob a qual o padrão
`id=1` era seguro. O id continua selecionando; o nome só confirma, porque nome
é editável na tela. `mostrar` e `diff` seguem livres: são somente leitura e são
o que o operador usa para descobrir qual id é o certo.

**Falta, e precisa de você:** criar na tela do Kuma da VPS uma quarta
notificação (`Alerta OTRS Postes`, duplicando uma das três — as três
compartilham bot token e chat) e o monitor apontando para a aplicação local.
O script pede a senha por `getpass` e eu não a tenho.
| 10. backup + pull pelo ZimaOS | **feito e provado** — ver abaixo |

##### Passo 10, em detalhe (10/10/2026)

**Camada 1 — rotação local na VPS.** Serviço `backup` no ar; primeira rodada:
`historico-20261010-091647.db · 205 chamados · 312 KB · 0 antigos removidos`.

**Camada 2 — pull pelo ZimaOS.** `scripts/pull_backup_vps.sh`, rodando pelo
serviço `backup_vps` do compose do ZimaOS. Container e não cron, pelo motivo
de sempre: raiz imutável e `/var` em tmpfs — crontab some num reboot.

Puxa, não recebe: medido que **ZimaOS → VPS:22 está aberto** e o inverso não
(este box não expõe porta TCP; publica por túnel de saída).

**A chave é restrita, e isso foi provado, não suposto.** No `authorized_keys`
da VPS ela entra com
`command="/usr/bin/rrsync -ro /home/ubuntu/otrs-bot-backups",restrict`:

| tentativa | resultado |
|---|---|
| puxar os backups | **2 arquivos, 319.640 bytes, exit 0** |
| abrir shell com a chave | `rrsync error: SSH_ORIGINAL_COMMAND does not run rsync` |
| ler o `.env` da VPS com ela | caminho **aprisionado** dentro do diretório de backup |

Mesmo que o ZimaOS seja comprometido, essa chave lê 14 arquivos de backup e
nada mais.

**Copiar não é verificar**, então o script confere: `integrity_check` + contagem
em cada `.db` que chegou, num container descartável com a imagem do projeto (o
host não tem python com sqlite3 garantido). Primeira verificação real:
`historico-20261010-091647.db → integrity=ok, chamados 205, agendamentos 151,
usuarios 3` — idêntico à origem. Integridade ruim **não apaga nada**: backup
suspeito vale mais que nenhum, mesma regra do `backup_historico.py`.

> **Falta deployar.** O serviço `backup_vps` está declarado no compose e o
> `otrs_backup_vps` entrou nos `ALVOS` do watchdog (o teste de coerência exige
> os dois juntos, e a mutação confirma que ele acusa nos dois sentidos). Mas o
> `scripts/otrs-watchdog.sh` **não sobe pelo `deploy.sh`** — vai por `scp`,
> conforme as instruções no topo do próprio arquivo.

**Decisão de cutover ainda em aberto:** `EVOLUTION_API_URL` continua
`http://127.0.0.1:4100` na cópia da VPS, e lá isso não existe. Inerte enquanto
o executor não roda; no cutover precisa de resposta, que é a Fase 3.

### Fase 2 — o corte

> **Virou script: `scripts/cutover-vps.sh`.** Os passos abaixo continuam
> valendo como explicação do PORQUÊ de cada um, mas não são para digitar — o
> projeto já aprendeu que passo digitado é passo esquecido, e foi por isso que
> o `deploy.sh` deixou de ser runbook no `CLAUDE.md`.
>
> ```bash
> scripts/cutover-vps.sh --dry-run     # mostra o plano, não muda nada
> scripts/cutover-vps.sh --confirmar   # executa
> ```
>
> Exige `--confirmar` explícito, diferente do `deploy.sh`: um deploy repete
> algo feito dezenas de vezes; isto acontece uma vez e para a operação por
> alguns minutos.
>
> **Dry-run validado em 11/10/2026** contra os dois servidores: as seis
> pré-condições passaram e o estado ANTES saiu correto (chamados 205,
> agendamentos 151, usuarios 3, sessoes 5, notificacoes_enviadas 142).
>
> O script **não apaga nada no ZimaOS** — containers parados e banco intacto —
> e **não mexe na entrada pública**: o `bototrs` segue no ZimaOS até alguém
> repontar no painel da Cloudflare, que é o rollback mais barato que existe.

11. `docker stop otrs-watchdog` **primeiro**. Conferir
    `.State.Running` → false, e conferir de novo **depois de 60 s** — "parou"
    não é evidência; "continuou parado depois de uma volta do laço" é.
12. Parar `otrs_executor`, `otrs_web`, `otrs_api`, `otrs_backup`. Confirmar pelo
    `/api/saude` que o heartbeat envelheceu além de `limite_segundos=420`.
13. Copiar com `sqlite3 .backup` (**nunca `cp`**) — ou reusar
    `scripts/backup_historico.py`, que é a mesma API e já confere a cópia.
14. **Conferir as CINCO contagens**, não uma: `chamados`, `agendamentos`,
    `usuarios`, `sessoes`, `notificacoes_enviadas`. Em 09/10 eram
    203 / 150 / 3 / 2 / 142. O `deploy.sh` confere só a primeira — correto para
    deploy, cego para migração: perder `usuarios` passaria batido e ninguém
    entraria no painel.
15. Levar à mão o que o `deploy.sh` não leva e é gitignored: **`.env` e
    `notificacoes.json`**. Sem o segundo, `destinos` vem vazio, o código grava
    "nenhum destinatário configurado" e `chamados_sem_aviso()` acende 503 — com
    a Evolution sã, que é o diagnóstico mais confuso possível.
16. Subir, verificar, e só então liberar o executor.

**Rollback**: o ZimaOS continua de pé com os containers parados e o banco
intacto. Voltar é religar lá e parar aqui — na mesma ordem, watchdog por último.

#### O corte, em 11/10/2026 às 12:10

Janela: **domingo**, quando o sistema não consulta status por desenho; fila
vazia, trava de automação livre, próximo agendamento só em 13/10 às 08:00.

```
as cinco contagens      205 · 151 · 3 · 5 · 142   (bateram)
integrity_check         ok          md5 conferido nas duas pontas
EVOLUTION_API_URL       reescrito para 10.10.10.10:4100 na cópia
executor                vivo, e alcança a Evolution pelo túnel (404)
/api/saude              {"ok": true, "problemas": []}
```

O `ok: true` com zero problemas foi a primeira vez — antes o executor faltava
por desenho.

**O que o corte expôs, e já está corrigido:** o script copiava banco e
segredos e **não copiava o código**, porque eu supus que a cópia da Fase 1
ainda estivesse atual. Não estava — a Fase 1 copiou no commit `41c9a92` e três
versões subiram depois. A VPS passou a servir produção em **v1.52.2** com o
repositório em **v1.53.1**.

Nesse caso específico **nenhum código de aplicação havia mudado** (só
ferramenta, teste e documentação), então não houve risco de comportamento — mas
o `VERSION` mentia e a aba Changelog servia conteúdo velho. O script ganhou o
passo 3b (copiar o código, preservando o `docker-compose.yml` da VPS) e, no
passo 6, a conferência de que a versão na VPS é a do repositório — a mesma que
o `deploy.sh` já fazia, e que existe justamente porque esse esquecimento é fácil.

#### O primeiro deploy pela VPS, em 11/10/2026 às 13:55

Até aqui a VPS tinha recebido código por cópia manual e pelo
`cutover-vps.sh`. Este foi o primeiro `scripts/deploy.sh` de verdade apontado
para ela, e passou nos nove checks do passo 7 com `EXIT=0`.

O script ganhou um **perfil de alvo** para isso: um `case "$ALVO"` no topo com
tudo que depende de máquina, `--alvo vps` por padrão e `--alvo zimaos` para o
rollback. UM script e não dois, pelo contrário do que o `docker-compose.vps.yml`
decidiu para si — e a diferença é o que cada arquivo descreve: o compose
descreve *o que roda*, então lê-lo inteiro é ler a verdade; o `deploy.sh`
descreve *passos*, e passo duplicado é passo que divergem. As correções da
v1.52.1 (`docker restart` não troca imagem) e da v1.52.2 (serviço novo não
nasce de restart) teriam que ser descobertas duas vezes.

Três coisas que a VPS impõe e que **não eram parâmetro, eram descoberta**:

| | VPS | ZimaOS |
|---|---|---|
| API no host | **nenhuma porta** (`curl localhost:4600` → `000`) | `localhost:4600` |
| `sudo` | não existe (arquivos são do `ubuntu`) | obrigatório, senha por stdin |
| executor | atrás de `profiles: ["cutover"]` | sobe com o `up` |

A primeira é a mais perigosa porque falha **calado**: sem tratar, o passo 1 e o
passo 7 mediriam vazio nos DOIS lados e a comparação "bateria". O endereço lá é
o IP do bridge (`docker inspect`), resolvido no remoto **a cada chamada** —
calcular uma vez e guardar estaria errado, porque o recreate do passo 6 troca
esse IP.

##### O que o deploy expôs, e já está corrigido

O script morria **sem imprimir nada** quando o destino estava fora do ar:
`set -o pipefail` mais um `grep` sem match matavam a medição antes do `morrer`
que existe exatamente para dizer que a API não respondeu. Medido com
`--alvo zimaos` e os containers parados: saída com código 1 e nenhuma linha,
nem no stderr. É o pior lugar possível para ficar mudo — no passo 1 é o
rollback, onde o destino está fora do ar por definição; nas medições da 4500 é
*depois* de os arquivos já terem sido copiados e os containers reiniciados.

De passagem, o guarda do portão acusava **"O LOGIN NÃO ESTÁ PROTEGENDO"**
quando o `curl` devolvia `000`. Essa é a frase mais grave do script, e com
razão — até a v1.41.3 o sistema esteve publicado sem autenticação nenhuma. Mas
front fora do ar e front que recusa são coisas diferentes: falta de resposta é
falta de prova, não prova de falha.

E o passo 7 mandava abrir `http://10.10.10.10:4500`, o que na VPS significa
mandar o operador verificar a máquina errada — justamente o passo que existe
porque o 200 não prova que a tela renderiza.

#### Desempenho na VPS ARM — primeiras medições sob uso real (11/10/2026)

Com o sistema em produção e o operador usando as cinco abas. **O ARM não é
mais lento no caminho do Selenium**, que era a suspeita que motivou a Fase 4:

```
consulta de status (manual, "Atualizar agora")
  17:01:41  [status] atendendo pedido manual
  17:02:21  5/5 consultados, 5 registros atualizados
            → 40s para 5 chamados, ~8s cada

baseline medido no ZimaOS (CLAUDE.md): 45-63s
```

A espera que o operador percebe tem **duas fases** e soma até ~55s: até 15s
para o executor reivindicar o pedido (o ciclo dele é de 15s) mais os 40s da
consulta. É o comportamento projetado, e o botão fica desabilitado nas duas —
expor só a primeira foi bug real, com seis cliques em 25 minutos nos logs,
cada um custando uma sessão inteira do OTRS. Neste pedido o log mostra **um**
`atendendo pedido manual`: o botão segurou.

```
arranque do executor após o restart do deploy
  16:56:54.8  container iniciado
  16:56:55.9  "Executor de agendamentos subindo como PROCESSO PRÓPRIO"
              → 1,1s
```

O `pip install` do `command:` é **no-op** — todas as linhas saem como
"Requirement already satisfied", porque a imagem própria já traz as
dependências. Era a suspeita inicial para a demora percebida, e estava errada.

**O que isso não prova, e importa:** a consulta é **serial**. São ~8s por
chamado e hoje há 5 abertos. Com 20 abertos o "Atualizar agora" passaria de 40s
para ~2min30, e aí a espera deixa de ser razoável para um clique. Não é
problema hoje; é o número a reconferir quando a fila de abertos crescer.

> **Resolvido na v1.54.0, em 14/10/2026.** A fila de abertos chegou a 22 antes
> do previsto. A consulta deixou de abrir uma tela por chamado e passou a ler o
> estado pela busca do OTRS: **0,27s por chamado** em vez de ~4s, rodada de
> 15,7s em vez dos ~98s que esses 22 custariam. A espera continua serial — o
> que mudou é quanto custa cada passo. Ver convenção 8 do `CLAUDE.md`.

##### A criação de chamado, medida às 14:17 (chamado de teste)

O caminho crítico — o único que abre chamado de verdade — rodou na VPS pela
primeira vez desde o corte. **70,2s**, contra mediana de 71s e faixa de 64-83s
das 41 execuções medidas no ZimaOS x86 em 10/10. Mesmo número, outra
arquitetura.

```
17:17:52.17  Chrome headless abrindo          ]
17:17:52.85  acessando o OTRS                 ]  0,7s  o driver subiu
17:18:02.09  login efetuado                      9,2s
17:18:27.93  pai 2026101162000242 criado        25,8s
17:18:34.12  TicketID do pai: 318888             6,2s
17:19:00.98  filho 2026101162000251 criado      26,9s
17:19:01.00  TicketID do filho: 318889
17:19:01.45  logout explicito                    0,5s
17:19:02.32  WhatsApp enviado                    0,9s
             total 70,2s | atraso 0min | resultado OK
```

Os três pontos que a migração ainda não havia exercitado, todos verdes:

- **O logout no `finally`** rodou. É o que trava o PRÓXIMO login quando falha,
  e nenhuma execução tinha passado por ele aqui.
- **O WhatsApp pelo túnel WireGuard** saiu em 0,78s — primeiro envio real da
  VPS. No corte a Evolution respondia 404, o que provava rota e não envio.
- **O `ticket_id`** foi colhido na criação (2 registros preenchidos), que é o
  que faz o link abrir o assistente de IA em vez do modo genérico.

E uma confirmação que vale mais do que parece: **zero** linhas de
`webdriver_manager` no log, e o Chrome subiu em 0,7s. O par `chromium` +
`chromium-driver` do apt, que a imagem própria instala desde a v1.52.0, está
sendo achado pelo ramo do "driver do sistema". Era o ponto que tornava a imagem
obrigatória em ARM: o `webdriver_manager` **não publica build aarch64**, então
o fallback que produção usava em TODO arranque no ZimaOS simplesmente não
existiria aqui. Até esta execução isso era inferência de leitura; agora é
medição.

Histórico 205 -> 206, `/api/saude` seguiu com `ok: true` e lista de problemas
vazia, e nenhum traceback, erro ou warning no ciclo inteiro.

### Fase 3 — WhatsApp

> **Desenhada e medida em 11/10/2026. É MUITO mais barata do que este plano
> dizia** — a conclusão anterior ("o túnel não alcança o host, trate como peça
> a projetar") estava certa sobre o sintoma e errada sobre o custo.

#### O que foi medido

O `wg-easy` do ZimaOS **já faz `MASQUERADE` de `10.8.0.0/24`**:

```
-A POSTROUTING -s 10.8.0.0/24 -o eth0 -j MASQUERADE
```

Então não falta encaminhamento — faltava apenas o lado da VPS **rotear** o
destino para dentro do túnel. O peer dela listava só
`10.8.0.0/24, 192.168.88.251/32`.

Acrescentando **um `/32`** (teste temporário, já revertido):

```
wg set wg0 peer <chave> allowed-ips 10.8.0.0/24,192.168.88.251/32,10.10.10.10/32
ip route replace 10.10.10.10/32 dev wg0
```

| do host da VPS | de dentro de um container em `otrsbot_interna` |
|---|---|
| Evolution `:4100` → **404** | Evolution → **404** |
| painel `:4500` → **200** | painel → **200** |
| ping → 0% perda, **16 ms** | — |

O `404` é a própria Evolution respondendo: a raiz dela não serve nada. E o
teste de dentro do container é o que importa — o executor da VPS roda em
`otrsbot_interna`, não em host network.

> Por que a leitura anterior errou: ela mediu `10.8.0.1`, que é o endereço
> **dentro do container do wg-easy**, e concluiu que o túnel não alcançava o
> host. Alcança — pelo IP do host, não pelo do gateway do túnel.

#### O desenho

**Opção escolhida: estender o túnel. Uma linha de config, zero código.**

1. Tornar o `/32` **persistente** no `wg0` da VPS (o `wg set` não sobrevive a
   reboot; precisa entrar no arquivo de configuração do peer).
2. Apontar `EVOLUTION_API_URL` para `http://10.10.10.10:4100` no `.env` da
   VPS. **Esta linha muda de qualquer jeito**: no ZimaOS ela é
   `127.0.0.1:4100` porque lá tudo compartilha o netns do host; na VPS, com
   rede bridge, `127.0.0.1` seria o próprio container.
3. Conferir por mutação, do jeito que o projeto exige: com o `/32` no lugar,
   o container alcança; sem ele, não (os dois lados já foram medidos acima).

**O que isso NÃO resolve, e precisa estar escrito:** o aviso de WhatsApp passa
a depender da internet de Patos de Minas — exatamente o link que motivou a
migração. O **chamado** deixa de depender (é o ganho da Fase 2); o **aviso**
não. Se o link cair, o chamado nasce e o supervisor não é avisado, que é a
sexta causa de 503 e vai acender o Kuma.

Isso é **degradação declarada, não resolvida** — e é aceitável como passo
intermediário justamente porque o chamado, que é o caminho crítico, já estará
fora de lá.

#### A alternativa de fundo, para depois

**Migrar a Evolution para a VPS.** Agora se sabe que é possível:
`evoapicloud/evolution-go` **tem arm64** no registry (a imagem instalada hoje
é `linux/amd64` porque o host é x86, não porque falte a outra).

Continua sendo mudança própria, com janela própria, e carrega o que a §9 e a
§10 já listam: **repareamento do número** (duas instâncias com o mesmo `jid`
em paralelo deslogam o aparelho), a **licença** valendo noutro host, migração
dos dois Postgres por `pg_dump` (cópia binária do data dir não atravessa
arquitetura), e **reaplicar o `idle_session_timeout`** — melhor ainda,
declarando-o no compose (`command: postgres -c idle_session_timeout=10min`),
que tira a correção do volume e a põe em arquivo versionado.

#### Aplicado em 11/10/2026

```
/etc/wireguard/wg0.conf   AllowedIPs = 10.8.0.0/24, 192.168.88.251/32, 10.10.10.10/32
wg syncconf               aplicado SEM derrubar a interface (handshake seguiu vivo)
ip route                  10.10.10.10 scope link dev wg0  (as outras duas intactas)
.env da VPS               EVOLUTION_API_URL=http://10.10.10.10:4100
```

**Achado que mudou o que "persistente" significa aqui:** o `wg-quick@wg0`
estava **`disabled`** e nada mais subia a interface — ela tinha sido levantada
à mão. Com a VPS de pé há 12 dias, isso nunca tinha aparecido, mas o túnel
**não sobreviveria a um reboot**, e o `/32` num arquivo que ninguém carrega
seria persistência de mentira. Agora `systemctl is-enabled wg-quick@wg0` →
`enabled`.

**E o cutover desfazia tudo isso.** O `scripts/cutover-vps.sh` copia o `.env`
do ZimaOS por cima do da VPS, e lá a linha é `127.0.0.1:4100` — correta
naquele host, errada aqui. Sem tratar, o corte reverteria a Fase 3 **sem
avisar**, e a regressão só apareceria no primeiro chamado criado depois. O
script passou a reescrever a linha na cópia, conferir o resultado, e — depois
que o executor sobe — **testar o alcance real da Evolution pelo túnel**, porque
o WhatsApp é best-effort e falharia calado.

#### Ordem recomendada

Fazer o `/32` **antes do cutover**. Custa uma linha e evita que a primeira
semana na VPS tenha o Kuma gritando a sexta causa a cada chamado criado —
alarme que mente na estreia é o jeito mais rápido de ninguém mais ler o Kuma.

#### Passos originais (mantidos pelo porquê)


17. Estender o túnel WireGuard (`AllowedIPs += 10.10.10.10/32`) e apontar
    `EVOLUTION_API_URL` para o ZimaOS. Mantém o número pareado e tira o caminho
    crítico de Patos; o aviso continua dependendo do link de lá.
18. Migrar a Evolution depois, se valer. Ao migrar: **reaplicar o
    `idle_session_timeout`** — melhor, declarar no compose
    (`command: postgres -c idle_session_timeout=10min`), tirando a correção do
    volume e pondo em arquivo versionado. Sem ela o WhatsApp morre sozinho em
    ~9 dias (§10).
19. Sessão única: **as duas Evolutions não podem ficar de pé ao mesmo tempo** —
    há um dispositivo pareado, e duas instâncias com o mesmo jid é conflito
    multi-device, cujo desfecho é o número pedir QR de novo.

### Fase 5 — a Evolution na VPS

> Executada a partir de 11/10/2026. Substitui a "alternativa de fundo" descrita
> na Fase 3: o túnel resolveu o alcance por uma linha e isso foi certo para o
> dia do corte, mas deixou a cadeia de aviso em
> `VPS → WireGuard → ZimaOS → evolution-go`. A internet de Patos de Minas
> caindo foi O MOTIVO de migrar o sistema, e o aviso continuava dependendo
> dela. O chamado abre do mesmo jeito — o WhatsApp é best-effort por desenho —
> e o supervisor não sabe. Em agosto isso já custou 27h.

#### Três previsões da Fase 3, e uma estava errada

A §"alternativa de fundo" listou o que a migração carregaria. Confrontando com
o que foi medido em 11/10:

| Previsão | Resultado |
|---|---|
| `evoapicloud/evolution-go` tem arm64 | **Certa.** E agora provada rodando: 0.7.2 de pé em aarch64. |
| Reaplicar o `idle_session_timeout`, melhor declarando no compose | **Certa, e feita exatamente assim.** Sai como `source: command line` no `pg_settings`. |
| **Repareamento do número** seria necessário | **ERRADA, e é a que mais importa.** |

A sessão do WhatsApp **não está em arquivo**: o `/app/dbdata` do ZimaOS está
vazio. Ela mora no Postgres, nas tabelas `whatsmeow_*` do `evogo_auth`. O dump
lógico a leva junto, então **não há QR para ler nem celular para ter em mãos**.
Isso derruba o custo da fase inteira: o que parecia exigir presença física
virou transferência de dados.

O que continua valendo da previsão: duas instâncias com o mesmo `jid` em
paralelo deslogam o aparelho. É o risco gêmeo ao dos dois executores, e a
mitigação é a mesma forma — `CONNECT_ON_STARTUP: "false"` faz subir o
container deixar de ser o mesmo que conectar, então o corte é um passo
explícito em vez de uma corrida.

#### Por que `pg_dump` e não cópia do diretório

O PostgreSQL não promete compatibilidade binária do data dir entre
arquiteturas. A origem é x86_64 e o destino é aarch64 — confirmado no destino:
`PostgreSQL 15.19 on aarch64-unknown-linux-musl`. Ambos são 64-bit
little-endian e na prática costuma funcionar, mas "costuma" não é critério
para o banco que guarda a sessão. São 74 MB: o dump lógico é barato e é
independente de arquitetura por construção.

Efeito colateral bom: como o banco nasce novo, o `idle_session_timeout`
**tinha** de ser redeclarado — o que forçou tirá-lo do volume e pô-lo no
compose. A correção que a Fase 3 recomendava ficou obrigatória em vez de
opcional.

#### Fase 1 — o que ficou pronto em 11/10/2026

Sem cortar nada: a Evolution do ZimaOS seguiu no ar e conectada o tempo todo.

```
imagem        evoapicloud/evolution-go:0.7.2 em arm64 (fixada; era :latest)
postgres      15-alpine, idle_session_timeout = 600000 ms (source: command line)
segredos      /home/ubuntu/evolution-go.env, 600, fora do git
senha do PG   ROTACIONADA, gerada dentro da VPS
rede          evolution_interna (própria) + otrsbot_interna (externa)
porta         127.0.0.1:4100 apenas, para depuração e pareamento
```

Dados conferidos tabela a tabela contra a origem:

```
whatsmeow_device         1       whatsmeow_pre_keys    834
whatsmeow_identity_keys  47      whatsmeow_contacts   1037
whatsmeow_sessions       47
```

E as duas verificações que fecham a fase:

- **A velha não foi derrubada**: nenhuma linha de `disconnect`/`conflict` no
  log dela, `Up 5 days`. É a prova de que o `CONNECT_ON_STARTUP` segurou.
- **O caminho novo já responde**: de dentro do `otrs_executor`, `evolution-go`
  resolve para o IP da rede compartilhada e o HTTP responde. Sem porta
  publicada e sem túnel.

A senha do Postgres foi rotacionada porque **a anterior vazou** durante o
levantamento: a máscara de leitura cobria `POSTGRES_PASSWORD` e não as URLs de
conexão, que embutem a mesma senha (`postgresql://evogo:<senha>@postgres...`).
O `tests/test_compose_evolution.py` passou a cobrir as duas formas, porque
máscara que esquece uma das formas é máscara que dá falsa confiança.

#### Fase 2 — o corte, em 11/10/2026 às 20:22

Janela de WhatsApp fora: **~6 minutos**. Domingo à noite, fila do OTRS vazia,
nada executando, próximo agendamento só na terça às 08:00.

```
20:19  para a Evolution da VPS (libera conexões do banco)
20:19  para a Evolution do ZimaOS  -> WhatsApp fora do ar
20:19  bancos recriados limpos na VPS; dump final restaurado
20:22  sobe a nova e POST /instance/connect
20:22  "Already logged in with JID" / "Successfully authenticated"
       Connected: true, LoggedIn: true
20:25  .env repontado, otrs_executor reiniciado, envio de teste OK
```

Contagens do dump FINAL conferidas contra a origem, todas iguais: device 1,
identity_keys 47, sessions 47, pre_keys 834, contacts 1037. A instância
`Bot_Whats` veio com o **token** preservado — e isso importa mais do que
parece: o OTRS autentica na Evolution com o TOKEN DA INSTÂNCIA, não com a
`GLOBAL_API_KEY` (medido comparando os três valores). Como o token viaja no
dump, **só a URL mudou no `.env`**:
`EVOLUTION_API_URL=http://evolution-go:4000`.

O teste de aceitação foi um envio real **pelo código do projeto**, de dentro do
`otrs_executor` — `ConfigManager` + `resolver_destinos_whatsapp` +
`EvolutionWhatsApp.enviar_texto` —, não um `curl` na API. Um `curl` provaria a
Evolution; isto prova a fiação inteira, que é o que quebra.

E a prova foi de ENTREGA, não de envio: a mensagem chegou no aparelho,
confirmada pelo destinatário às 20:25. A distinção não é preciosismo neste
canal — o modo de falha dele é justamente sumir sem erro, e um `enviar_texto`
que retorna sem exceção não prova que alguém recebeu. Foi o que aconteceu em
agosto: o chamado abriu, a chamada não falhou de forma visível, e dois
supervisores não souberam de uma troca de poste.

Um detalhe do protocolo que custou uma tentativa: `POST /instance/connect` com
corpo vazio responde `{"error":"EOF"}` — é o decoder JSON do Go reclamando.
Com `-d '{}'` funciona.

##### O watchdog religou a instância velha, 60 segundos depois

Está no log dele: `23:19:12 [watchdog] evolution-go parado (exited exit=0) -
iniciando`. A Evolution havia entrado no `ALVOS` poucas horas antes, quando
ainda era o canal de aviso naquele box; o corte a tirou de lá e a lista não
acompanhou.

**Foi inofensivo, e o motivo é a defesa que já estava no lugar**: o
`CONNECT_ON_STARTUP: "false"` faz subir o container deixar de ser o mesmo que
conectar, então a instância velha subiu ociosa e a nova seguiu com
`Connected: true` — verificado nos dois lados. Sem isso, duas instâncias com o
mesmo `jid` teriam derrubado a que acabara de virar produção, e o estrago
apareceria só no primeiro chamado que não avisasse ninguém.

A lição é sobre a FORMA do erro, não sobre o watchdog: toda lista que nomeia
containers é uma cópia da topologia, e topologia que muda deixa a cópia
mentindo. O `ALVOS` virou `uptime-kuma otrs_backup_vps`, e o teste que exigia
a Evolution ali agora exige que ela NÃO esteja.

##### Quem vigia o canal agora

O monitor #10 do Kuma do ZimaOS (porta da Evolution) foi apagado junto com o
corte. Na VPS a Evolution ainda não tem monitor próprio — e o detector que
resta é melhor do que um check de porta: **"chamado criado sem avisar
ninguém"** é uma das seis causas de 503 em `core/saude.py`, e ela mede se o
aviso SAIU, não se a porta está aberta. Um monitor de porta seria complemento,
não substituto.

##### O túnel WireGuard NÃO fica obsoleto

Parece que sim, e a inferência é fácil: ele foi montado na Fase 3 para a VPS
alcançar a Evolution, e a Evolution mudou de casa. **Não derrube.** Medido em
11/10/2026, depois do corte:

```
rota      10.10.10.10 dev wg0 src 10.8.0.6      wg0 de pé, 1 peer
Kuma #2   "Servidor Carlos PMS01" -> 10.8.0.1   só existe pelo túnel
Kuma #1   "Roteador Borda PMS01"  -> DDNS público, NÃO usa o túnel
```

O monitoramento de Patos de Minas passou a depender dele. E os dois monitores
juntos valem mais do que cada um sozinho: o #1 sai pela internet pública e o
#2 só pelo túnel, então **#1 verde com #2 vermelho** aponta para o túnel ou
para o servidor, e não para o link de Patos. Um monitor só não separaria isso
— que é justamente a distinção que importa num site cuja internet já caiu
duas vezes.

##### O que a Fase 2 deixou para trás, de propósito

Os containers da Evolution no ZimaOS ficam **parados com os dados intactos**
em `/DATA/AppData/evolution-go`, exatamente como os quatro do OTRS: é o
rollback. Voltar é subir os dois lá e repontar o `EVOLUTION_API_URL` — mas a
sessão terá divergido, porque quem está conectado agora é a instância da VPS.

### Fase 4 — tirar o Selenium

Só aqui, e pelos motivos medidos em 08/10 (estabilidade: 7 classes de falha
eliminadas), **não** para viabilizar ARM. Depende de haver fila de teste no
OTRS, ou do GenericInterface.

**Confirmado sob uso real em 11/10**: a consulta de status na VPS ARM levou 40s
para 5 chamados, abaixo do baseline de 45-63s do ZimaOS x86. O argumento de
desempenho para tirar o Selenium continua não existindo — nesta e nas duas
vezes anteriores em que a medição o matou. O que sustenta a Fase 4 é
estabilidade, e só.

## O que NÃO está verificado

- **4 refutações não rodaram** (limite de uso, 09/10): a da imagem ARM, a dos
  dois executores, a da sessão única da Evolution e a do watchdog. Os três
  últimos são de cutover. O mecanismo de cada um está confirmado por leitura de
  código e medição; o que faltou foi alguém tentando derrubá-los.
- **O túnel de ponta a ponta** (ver aviso acima).
- **As regras de ingress da Oracle**: Kuma (3001), Portainer (8000/9443) e Samba
  (445/139) estão publicados em `0.0.0.0` e não respondem de fora — mas a regra
  que os fecha não é legível sem o console da Oracle. Não há `ufw`, e publicação
  do Docker contorna firewall de host. **Conferir no console antes de publicar
  qualquer porta.**
- **A licença da Evolution em outro host.**

## Riscos que não têm mitigação dentro deste plano

- **A VPS pode ser o próprio ponto único de falha.** Shape
  `VM.Standard.A1.Flex` 4/23Gi — exatamente a cota Always Free — com um
  `stress-ng` rodando há 23 h como root, que é o truque contra recuperação de
  instância ociosa. Se a Oracle recuperar a instância, some tudo junto: bot,
  banco e backup local.
- **Capacidade**: load 3,42 de 4 núcleos antes de o Chrome chegar. Vale limitar
  `cpus`/`mem` no compose para o robô não degradar o sistema financeiro e o
  portão MQTT que já moram lá.

## Pergunta em aberto que muda a prioridade

**O que exatamente as 2 quedas custaram?**

- Agendamento não executado → o plano está na ordem certa.
- Painel inacessível → a Fase 1 (entrada pelo Cloudflare) sobe de prioridade.
- WhatsApp não enviado → a Fase 3 sobe, e o túnel vira caminho crítico.

## Proveniência

Levantamento de 09/10/2026 em cinco frentes paralelas (imagem/navegador,
WhatsApp/Evolution, dados/backup/disco, rede/segurança/monitoramento,
capacidade/deploy), com verificação adversarial dos bloqueios — cada verificador
instruído a **refutar** antes de aceitar. 29 bloqueios levantados, 11
verificados, **nenhum sobreviveu como "impede"**: todos viraram "degrada" ou
"custa X". Medições feitas por leitura nos dois servidores; nada foi alterado.
