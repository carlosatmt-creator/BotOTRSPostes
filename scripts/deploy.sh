#!/usr/bin/env bash
#
# Deploy do BotOTRSPostes. Roda na MÁQUINA DE DESENVOLVIMENTO (Git Bash no
# Windows serve), não no servidor.
#
#     scripts/deploy.sh --dry-run             # plano para a VPS, sem mudar nada
#     scripts/deploy.sh                       # sobe na VPS (produção)
#     scripts/deploy.sh --alvo zimaos         # sobe no ZimaOS (rollback)
#
# O PADRÃO É A VPS porque é ela que serve `bototrs.mapfiber.com.br` desde o
# cutover de 11/10/2026. O ZimaOS segue alcançável de propósito: é para onde o
# rollback volta, e um script que só sabe falar com a máquina nova deixa o
# caminho de volta sem ferramenta justamente na hora em que ele é preciso.
#
# UM script com perfil declarado, e não dois scripts nem `${VAR:-padrão}`
# espalhado pelo corpo. O raciocínio é o mesmo registrado no topo do
# `docker-compose.vps.yml`, com UMA diferença que inverte a conclusão: o compose
# descreve o que roda em cada lugar, então ler o arquivo inteiro é ler a
# verdade; este script descreve PASSOS, e passo duplicado é passo que divergem.
# A correção da v1.52.1 (`docker restart` não troca imagem) e a da v1.52.2
# (serviço novo não nasce de restart) teriam que ser descobertas duas vezes.
# Então o que varia fica preso no bloco de perfil abaixo, e o corpo não sabe
# em que máquina está.
#
# Por que existe: o runbook estava no CLAUDE.md e era remontado à mão a cada
# subida. Passo que se digita é passo que se esquece — e os dois que mais
# custam esquecer aqui são o backup do banco e a conferência do estado ANTES,
# sem a qual "parece que subiu" nunca vira verificação.
#
# O que ele NÃO faz, de propósito:
#
# - não faz build no servidor (não existe build lá; o `web/dist` vai pronto);
# - não guarda senha nenhuma. No ZimaOS a do `sudo` vem de `ZIMAOS_SUDO` no
#   ambiente ou é perguntada na hora; na VPS não há sudo nenhum, porque lá os
#   arquivos são do próprio `ubuntu` que entra pelo SSH;
# - não reinicia o `otrs_executor` com fila ocupada: mataria um Selenium em
#   voo, e chamado pela metade é o pior estrago possível aqui.
#
# Aborta no primeiro problema (`set -e`), e cada etapa confere o próprio
# resultado em vez de confiar no código de saída do `cp`.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

DRY_RUN=0
ALVO="vps"
# Ver o guarda do passo 0. Existe para o caso em que a VPS está viva E a volta
# para o ZimaOS é deliberada -- mas aí o executor de lá tem de ser parado
# ANTES, e a flag é o lugar onde se declara que isso foi feito.
IGNORAR_VPS_VIVA=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --mesmo-com-a-vps-viva) IGNORAR_VPS_VIVA=1 ;;
    --alvo)    ALVO="${2:-}"; shift ;;
    --alvo=*)  ALVO="${1#--alvo=}" ;;
    *) printf 'uso: %s [--dry-run] [--alvo vps|zimaos] [--mesmo-com-a-vps-viva]\n' "$0" >&2; exit 2 ;;
  esac
  shift
done

# O painel da VPS, fora do `case` de propósito: o perfil `vps` o usa como
# destino, e o guarda do perfil `zimaos` o usa como PERGUNTA ("ela ainda está
# servindo?"). Duas cópias do mesmo endereço divergiriam, e a do guarda
# divergindo em silêncio é a pior: ele passaria a perguntar a um lugar que não
# responde e liberaria sempre.
PAINEL_VPS="https://bototrs.mapfiber.com.br"

# ---------------------------------------------------------- perfil do alvo
#
# TUDO que depende de máquina mora aqui. O corpo do script lê estas variáveis e
# não sabe onde está rodando — é o que permite uma correção de passo valer para
# os dois hosts de uma vez.
case "$ALVO" in
  vps)
    # Produção desde 11/10/2026. Os arquivos são do `ubuntu`, que é quem entra
    # pelo SSH, e o `docker` responde sem sudo (medido) -- então não há senha
    # nenhuma neste caminho.
    SERVIDOR="${VPS_HOST:-ubuntu@64.181.186.81}"
    CHAVE="${VPS_CHAVE:-/c/Users/Carlos/Desktop/CARLOS_VPS_SP01/ssh-key-2026-04-09.key}"
    REMOTO="/home/ubuntu/otrs-bot"
    COMPOSE_FONTE="docker-compose.vps.yml"
    DISCO="/"
    PRECISA_SUDO=0
    COMPOSE_ENV=""
    COMPOSE_BIN="docker compose"
    # O executor está atrás de `profiles: ["cutover"]` no compose da VPS, e
    # isso é trava deliberada contra dois executores vivos. O `up` precisa
    # declarar o perfil, senão o serviço é ignorado em silêncio.
    PERFIL="--profile cutover"
    # A API da VPS NÃO PUBLICA PORTA (medido: `curl localhost:4600` devolve
    # 000). Ela existe só na rede interna do compose, que é mais forte do que
    # escutar em 127.0.0.1 -- e é por isso que aqui o endereço é o IP do
    # bridge, resolvido NO REMOTO a cada chamada. Calcular de novo toda vez
    # não é desperdício: o recreate do passo 6 TROCA esse IP, e um valor
    # guardado faria a verificação do passo 7 medir um container que não
    # existe mais.
    URL_API='$(docker inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}" otrs_api):4600'
    # Aqui o CLI e normal: `docker build` e o buildx respondem, e o
    # `~/.docker` do `ubuntu` e gravavel (medido).
    # A VPS entra pelo tunel Cloudflare: o 127.0.0.1:4500 dela NAO e
    # alcancavel de fora, e o passo 7 e justamente o do humano abrindo a
    # tela. Mandar o endereco interno seria mandar verificar nada.
    URL_PAINEL="$PAINEL_VPS"
    BUILD_DICA="     cd $REMOTO && docker build -t IMAGEM ."
    ;;
  zimaos)
    # Máquina antiga, mantida para rollback. Aqui os arquivos são de root e o
    # CLI do Docker não acha `docker compose` -- as duas razões do sudo e do
    # caminho absoluto do plugin.
    SERVIDOR="${ZIMAOS_HOST:-carlos@10.10.10.10}"
    CHAVE="${ZIMAOS_CHAVE:-$HOME/.ssh/zimaos_actual}"
    REMOTO="/DATA/AppData/otrs-bot"
    COMPOSE_FONTE="docker-compose.yml"
    DISCO="/DATA"
    PRECISA_SUDO=1
    # `/DATA/.docker` é de root e o plugin não está no PATH do CLI.
    COMPOSE_ENV="export DOCKER_CONFIG=/tmp/dockercfg-otrsbot && mkdir -p \$DOCKER_CONFIG &&"
    COMPOSE_BIN="/usr/lib/docker/cli-plugins/docker-compose"
    PERFIL=""
    # Lá tudo compartilha o netns do host (`network_mode: host`), então a API
    # está no loopback mesmo.
    URL_API="localhost:4600"
    URL_PAINEL="http://10.10.10.10:4500"
    # O `docker build` do ZimaOS nao acha o plugin buildx, e o config padrao
    # /DATA/.docker nao e gravavel pelo usuario -- dai as duas linhas.
    BUILD_DICA="     export DOCKER_CONFIG=/tmp/dockercfg && mkdir -p \$DOCKER_CONFIG
     /usr/lib/docker/cli-plugins/docker-buildx build --load -t IMAGEM <dir-com-Dockerfile>"
    ;;
  *)
    # `morrer` ainda nao existe aqui: o perfil tem que valer antes dos
    # helpers, porque eles nao dependem dele e ele depende do que o perfil
    # escolhe.
    printf '\n\033[0;31mABORTADO: alvo desconhecido: %s (use vps ou zimaos)\033[0m\n' "$ALVO" >&2
    exit 1 ;;
esac

VERSAO="$(tr -d ' \r\n' < "$RAIZ/VERSION")"
CARIMBO="$(date +%Y%m%d-%H%M%S)"
STAGING="/tmp/deploy-$VERSAO-$CARIMBO"

azul()    { printf '\n\033[1;34m== %s\033[0m\n' "$*"; }
ok()      { printf '   \033[0;32mok\033[0m %s\n' "$*"; }
aviso()   { printf '   \033[0;33m!!\033[0m %s\n' "$*"; }
morrer()  { printf '\n\033[0;31mABORTADO: %s\033[0m\n' "$*" >&2; exit 1; }

remoto()  { ssh -i "$CHAVE" -o BatchMode=yes "$SERVIDOR" "$@"; }

# O `sudo -S` lê a senha do stdin. Ela nunca é escrita em arquivo nem fica na
# linha de comando do servidor (onde qualquer `ps` a leria).
#
# A saída passa por `sed`, não por `grep -v`: o prompt do sudo sai SEM quebra de
# linha, então ele gruda na primeira linha real ("Password: core-ok") e um
# `grep -v '^Password:'` comeria a linha inteira — foi assim que a primeira
# versão deste script escondeu uma falha de instalação.
#
# E o status é propagado: um comando remoto que falha ABORTA o deploy. Engolir
# o erro aqui é pior do que não ter script nenhum, porque o "ok" mente.
raiz_remota() {
  local saida
  # Na VPS não há sudo: os arquivos são do usuário que entra. Chamar `sudo` ali
  # pediria senha que não existe e prenderia o deploy num prompt invisível.
  if [ "$PRECISA_SUDO" = "0" ]; then
    remoto "sh -c '$1'"
    return
  fi
  if saida="$(remoto "sudo -S sh -c '$1'" <<< "$SENHA_SUDO" 2>&1)"; then
    printf '%s\n' "$saida" | sed -e 's/^Password: //' -e '/^\[sudo\]/d' | grep -v '^$' || true
  else
    printf '%s\n' "$saida" | sed -e 's/^Password: //' -e '/^\[sudo\]/d' >&2
    morrer "comando remoto falhou: $1"
  fi
}

# ---------------------------------------------------------------- 0. checagens
azul "0. Antes de tocar em qualquer coisa ($ALVO: $SERVIDOR)"

# ---------------------------------------------------------------------------
# O ZimaOS é ROLLBACK, e rollback instalado com a produção viva é chamado
# duplicado.
# ---------------------------------------------------------------------------
# Subir os containers de lá com o executor da VPS no ar põe DOIS executores no
# mundo, cada um com um `historico.db` que não enxerga o do outro:
# `reivindicar_agendamento()` e `adquirir_lock_automacao()` protegem dentro de
# UM host. Duas instâncias vivas significam dois chamados iguais numa fila que
# equipe de campo atende, e isso não tem desfazer.
#
# Até 15/10/2026 o que impedia isso era ACIDENTE, não desenho: o passo 1
# abortava porque a API do ZimaOS está parada. E a mensagem daquele abort
# manda subir os containers -- ou seja, apontava para o gatilho. É a mesma
# forma do watchdog que religou a Evolution: instrução correta antes do corte,
# perigosa depois dele.
#
# O guarda pergunta ao OUTRO host, e só recusa quando ele está
# COMPROVADAMENTE vivo. No rollback de verdade a VPS está morta -- e aí o
# guarda libera, porque é exatamente para esse caso que o ZimaOS existe.
# A pergunta certa é "o executor dela está VIVO?", e não "o campo existe?".
# Testar presença bloqueava exatamente o failover que este caminho serve: com
# o `otrs_executor` da VPS morto e o front de pé, o `/api/saude` responde 503
# com `ha_segundos` ALTO -- e o guarda recusava, dizendo "a VPS ainda está
# servindo: sinal há 5400s", que se contradiz na própria frase. Sobrava só o
# `--mesmo-com-a-vps-viva`, cuja mensagem manda parar um executor já parado.
#
# E a extração deixou de ser `grep | cut` sobre JSON: aquela forma também
# falhava na direção OPOSTA, liberando calada se o corpo ganhasse um espaço
# depois dos dois-pontos. Agora o padrão tolera espaço e o `tr -dc` tira só os
# dígitos, então nenhuma das duas variações muda o veredito.
if [ "$ALVO" = "zimaos" ] && [ "$IGNORAR_VPS_VIVA" = "0" ]; then
  SAUDE_VPS="$(curl -s --max-time 20 "$PAINEL_VPS/api/saude" 2>/dev/null || true)"
  SINAL="$(printf '%s' "$SAUDE_VPS" | grep -oE '"ha_segundos":[[:space:]]*[0-9]+' \
           | head -1 | tr -dc '0-9' || true)"
  # O limiar viaja na própria resposta (`HEARTBEAT_MAX_S`), então ele não é
  # repetido aqui -- o 420 é só o que fazer se a resposta vier sem ele.
  LIMITE="$(printf '%s' "$SAUDE_VPS" | grep -oE '"limite_segundos":[[:space:]]*[0-9]+' \
            | head -1 | tr -dc '0-9' || true)"
  LIMITE="${LIMITE:-420}"

  if [ -z "$SINAL" ]; then
    ok "a VPS não respondeu — rollback liberado"
  elif [ "$SINAL" -gt "$LIMITE" ]; then
    # ESTE é o failover de verdade: a máquina responde, o executor não
    # trabalha. Liberar e DIZER por quê, para quem está no meio do incidente
    # não achar que o guarda simplesmente não rodou.
    aviso "a VPS responde, mas o executor dela está MUDO há ${SINAL}s (teto ${LIMITE}s)"
    ok "é o caso que o rollback existe para atender — liberado"
  else
    morrer "a VPS AINDA ESTÁ SERVINDO: o executor dela deu sinal há ${SINAL}s (teto ${LIMITE}s).
   Instalar o rollback agora e subir os containers daqui poria um SEGUNDO
   executor no ar — dois bancos que não se enxergam, e chamado DUPLICADO numa
   fila que equipe de campo atende.

   Para rolar de volta de verdade, PARE o executor da VPS primeiro:
     ssh -i <chave> ubuntu@<vps> 'docker stop otrs_executor'

   E ao subir aqui, suba SEM o executor enquanto confere:
     $COMPOSE_BIN -f $REMOTO/docker-compose.yml up -d web api

   Se o executor da VPS já está parado e você sabe o que está fazendo:
     $0 --alvo zimaos --mesmo-com-a-vps-viva"
  fi
fi

[ -f "$RAIZ/VERSION" ] || morrer "não achei o arquivo VERSION"
[ -f "$RAIZ/web/dist/index.html" ] || morrer "web/dist não existe — rode: npm run build --prefix web"

if [ -n "$(git -C "$RAIZ" status --porcelain -- . ':!.claude')" ]; then
  morrer "há mudanças não commitadas. O deploy tem que ser de um commit conhecido."
fi
COMMIT="$(git -C "$RAIZ" rev-parse --short HEAD)"
ok "commit $COMMIT, versão $VERSAO"

# O bundle precisa ser DESTA versão: é exatamente o esquecimento que a tela
# passou a denunciar, e é melhor pegar aqui do que depois, em produção.
if ! grep -qF "$VERSAO" "$RAIZ"/web/dist/assets/*.js; then
  morrer "o bundle em web/dist não carrega a versão $VERSAO — rode: npm run build --prefix web"
fi
ok "web/dist carimbado com a v$VERSAO"

# A senha so e pedida onde ela EXISTE. Perguntar na VPS seria prompt para um
# sudo que o script nem chama -- e prompt que ninguem entende e prompt que se
# responde errado.
if [ "$DRY_RUN" = "0" ] && [ "$PRECISA_SUDO" = "1" ]; then
  if [ -n "${ZIMAOS_SUDO:-}" ]; then
    SENHA_SUDO="$ZIMAOS_SUDO"
  else
    read -r -s -p "   senha do sudo em $SERVIDOR: " SENHA_SUDO && echo
  fi
else
  SENHA_SUDO="(nao se aplica)"
fi

# ---------------------------------------------------------------- 1. estado antes
azul "1. Estado ANTES (é o que transforma 'parece que subiu' em verificação)"

remoto "df -h $DISCO | tail -1"

# TODA medicao aqui termina em `|| true`, e isso NAO e desleixo: o script roda
# com `set -o pipefail`, e um `grep` sem match devolve 1. Com a API fora do ar o
# curl volta vazio, o grep falha, e o `set -e` matava o script AQUI -- antes do
# `morrer` logo abaixo, que existe exatamente para dizer que a API nao
# respondeu. Resultado medido: `--alvo zimaos` (containers parados) saia com
# codigo 1 e NENHUMA linha de diagnostico, nem no stderr. Isso e o pior momento
# possivel para ficar mudo, porque e o rollback: o destino esta fora do ar por
# definicao. O `|| true` troca o STATUS e nao a saida -- o `wc -l` ja escreveu
# o "0" --, e e o "0" que faz o guarda explicito disparar com mensagem.
#
# As medicoes vao na API DIRETA (4600), nao na 4500: desde a v1.42.0 o proxy
# exige sessao e um curl sem cookie leva 401 -- o histórico viria com 0
# registros e o script abortaria dizendo que "a API não respondeu direito".
# Foi exatamente o que aconteceu no primeiro deploy da v1.43.0. A API em si
# nao mudou: leitura e livre, e isto roda no proprio servidor. A 4500 segue
# sendo usada onde o objetivo E testar front+proxy juntos (saude e bundle).
VERSAO_ANTES="$(remoto "curl -s \"$URL_API/openapi.json\"" | grep -o '"version":"[0-9.]*"' | head -1 | cut -d'"' -f4 || true)"
HISTORICO_ANTES="$(remoto "curl -s \"$URL_API/historico?limite=500\"" | grep -o chamado_pai | wc -l | tr -d ' ' || true)"
AGENDAMENTOS_ANTES="$(remoto "curl -s \"$URL_API/agendamentos\"" | grep -o '"id":' | wc -l | tr -d ' ' || true)"
FILA="$(remoto "curl -s \"$URL_API/execucoes\"" || true)"
[ -n "$VERSAO_ANTES" ] || morrer "a API em $SERVIDOR não respondeu em $URL_API.
   Se o alvo está parado, suba SÓ o front e a API — nunca o executor, que é o
   que abre chamado e não pode existir em dois lugares ao mesmo tempo:
     $COMPOSE_BIN -f $REMOTO/docker-compose.yml up -d web api"
[ "$HISTORICO_ANTES" -gt 0 ] || morrer "o histórico veio com 0 registros — a API em $SERVIDOR não respondeu direito"

ok "versão $VERSAO_ANTES · histórico $HISTORICO_ANTES · agendamentos $AGENDAMENTOS_ANTES · fila $FILA"

# A IMAGEM PRECISA JA EXISTIR NO SERVIDOR. Este script nao constroi nada, e o
# compose usa `pull_policy: never` -- entao um restart com a imagem ausente nao
# cai para o Docker Hub: ele simplesmente NAO sobe, e os quatro containers
# morrem juntos, inclusive a API que daria o diagnostico.
#
# Ate 09/10/2026 isso nao podia acontecer, porque a imagem era publica
# (`cimg/python:3.11-browsers`) e ja estava la desde sempre. Com a imagem
# propria, construida a parte pelo `Dockerfile` da raiz, passou a ser um jeito
# novo de derrubar producao inteira -- e silencioso, porque o restart "funciona".
IMAGEM="$(grep -m1 -oE 'image: (otrsbot/[^[:space:]]+)' "$RAIZ/$COMPOSE_FONTE" | cut -d' ' -f2)"
if [ -n "$IMAGEM" ]; then
  if remoto "docker image inspect '$IMAGEM' >/dev/null 2>&1"; then
    ok "imagem $IMAGEM presente no servidor"
  else
    # A instrucao de construcao sai do PERFIL: ela difere por maquina e dar a
    # do host errado aqui e mandar alguem construir onde o comando nem existe,
    # justamente no momento em que producao esta parada esperando a imagem.
    morrer "a imagem $IMAGEM NAO existe em $SERVIDOR e o compose nao faz pull (pull_policy: never).
   Construa antes, no servidor:
${BUILD_DICA//IMAGEM/$IMAGEM}"
  fi
fi

# ---------------------------------------------------------------- 2. drift
azul "2. Alguém editou direto no servidor?"

DRIFT=0
for f in api.py web_server.py executor_main.py core/banco.py core/executor.py; do
  LOCAL_MD5="$(md5sum "$RAIZ/$f" | cut -d' ' -f1)"
  REMOTO_MD5="$(remoto "md5sum $REMOTO/$f 2>/dev/null" | cut -d' ' -f1)"
  if [ -n "$REMOTO_MD5" ] && [ "$LOCAL_MD5" != "$REMOTO_MD5" ]; then
    aviso "$f difere (normal se este deploy o altera)"
    DRIFT=1
  fi
done
[ "$DRIFT" = "0" ] && ok "nenhum arquivo remoto fora do esperado"

# ---------------------------------------------------------------- 3. backup
azul "3. Backup (banco + o que será trocado)"

if [ "$DRY_RUN" = "1" ]; then
  aviso "dry-run: pularia o backup .bak-v$VERSAO-$CARIMBO"
else
  raiz_remota "cd $REMOTO && cp logs/historico.db logs/historico.db.bak-v$VERSAO-$CARIMBO && cp -r core core.bak-v$VERSAO-$CARIMBO && cp -r web/dist web/dist.bak-v$VERSAO-$CARIMBO && cp api.py api.py.bak-v$VERSAO-$CARIMBO && cp web_server.py web_server.py.bak-v$VERSAO-$CARIMBO"
  MD5_BANCO="$(remoto "md5sum $REMOTO/logs/historico.db $REMOTO/logs/historico.db.bak-v$VERSAO-$CARIMBO" | awk '{print $1}' | uniq | wc -l | tr -d ' ')"
  [ "$MD5_BANCO" = "1" ] || morrer "a cópia do banco não bate com o original"
  ok "backup .bak-v$VERSAO-$CARIMBO, md5 do banco conferido"
fi

# ---------------------------------------------------------------- 4. envio
azul "4. Envio para $STAGING"

# A lista e de DESTINOS: e o que o passo 5 copia para o $REMOTO.
ARQUIVOS_RAIZ="VERSION api.py web_server.py executor_main.py CHANGELOG.md CLAUDE.md README.md tasks.md spec.md discovery-notes.md docker-compose.yml env.example pytest.ini .gitignore requirements-api.txt requirements-core.txt requirements-dev.txt requirements-web.txt"

# O compose e o UNICO arquivo que troca de nome no caminho: a VPS recebe o
# `docker-compose.vps.yml` COMO `docker-compose.yml`, para que um
# `docker compose` solto no diretorio remoto pegue o arquivo certo. Por isso
# ele sai da remessa generica e vai numa linha propria, com md5 conferido --
# instalar o compose do host errado trocaria a rede, as portas e QUEM EXECUTA.
ENVIAR_RAIZ="$(printf '%s\n' $ARQUIVOS_RAIZ | grep -v '^docker-compose.yml$' | tr '\n' ' ')"

if [ "$DRY_RUN" = "1" ]; then
  aviso "dry-run: enviaria $(echo "$ARQUIVOS_RAIZ" | wc -w) arquivos da raiz (o compose sai de $COMPOSE_FONTE) + core/ + scripts/ + web/dist/"
else
  # O staging é criado SEM sudo: SFTP entra como usuário comum e não escreve
  # em pasta de root. Custou uma queda descobrir isso.
  remoto "rm -rf $STAGING && mkdir -p $STAGING/core $STAGING/scripts $STAGING/web"
  ( cd "$RAIZ" && scp -q -i "$CHAVE" $ENVIAR_RAIZ "$SERVIDOR:$STAGING/" )
  scp -q -i "$CHAVE" "$RAIZ/$COMPOSE_FONTE" "$SERVIDOR:$STAGING/docker-compose.yml"
  ( cd "$RAIZ" && scp -q -i "$CHAVE" core/*.py "$SERVIDOR:$STAGING/core/" )
  # `scripts/*` pegaria o `__pycache__` junto e o scp para em diretório. O
  # `*.txt` é o template do Kuma: sem ele, `scripts/kuma_template.py` não
  # roda na VPS, que é justamente onde o Kuma de produção está.
  ( cd "$RAIZ" && scp -q -i "$CHAVE" scripts/*.py scripts/*.sh scripts/*.txt "$SERVIDOR:$STAGING/scripts/" )
  ( cd "$RAIZ" && scp -q -i "$CHAVE" -r web/dist "$SERVIDOR:$STAGING/web/" )

  for f in api.py core/banco.py web_server.py; do
    LOCAL_MD5="$(md5sum "$RAIZ/$f" | cut -d' ' -f1)"
    ENVIADO_MD5="$(remoto "md5sum $STAGING/$f" | cut -d' ' -f1)"
    [ "$LOCAL_MD5" = "$ENVIADO_MD5" ] || morrer "$f chegou diferente do que saiu"
  done
  # O compose vai conferido pelo nome de ORIGEM contra o de DESTINO -- o loop
  # acima compara caminhos iguais e nao alcancaria um arquivo renomeado.
  COMPOSE_MD5="$(remoto "md5sum $STAGING/docker-compose.yml" | cut -d' ' -f1)"
  [ "$COMPOSE_MD5" = "$(md5sum "$RAIZ/$COMPOSE_FONTE" | cut -d' ' -f1)" ] \
    || morrer "$COMPOSE_FONTE chegou diferente do que saiu"
  ok "arquivos no staging, md5 conferido ($COMPOSE_FONTE -> docker-compose.yml)"
fi

# ---------------------------------------------------------------- 5. instalação
azul "5. Instalação"

if [ "$DRY_RUN" = "1" ]; then
  aviso "dry-run: copiaria do staging para $REMOTO e trocaria o web/dist"
else
  # Um `sudo sh -c` só, com && entre os passos: `sudo a && b` rodaria o `b`
  # como usuário comum, que é como o core/ já ficou faltando uma vez.
  raiz_remota "cd $REMOTO && for f in $ARQUIVOS_RAIZ; do cp $STAGING/\$f \$f; done && cp $STAGING/core/*.py core/ && mkdir -p scripts && cp $STAGING/scripts/* scripts/ && rm -rf web/dist && cp -r $STAGING/web/dist web/dist && echo $COMMIT > .commit-instalado"
  INSTALADO="$(remoto "md5sum $REMOTO/api.py" | cut -d' ' -f1)"
  [ "$INSTALADO" = "$(md5sum "$RAIZ/api.py" | cut -d' ' -f1)" ] || morrer "api.py não foi instalado"
  # O bundle é o que mais some num deploy pela metade, e é o que menos grita:
  # a tela velha continua funcionando. Conferir aqui é barato.
  DIST_OK="$(remoto "grep -l $VERSAO $REMOTO/web/dist/assets/*.js 2>/dev/null | wc -l" | tr -d ' ')"
  [ "$DIST_OK" -ge 1 ] || morrer "o web/dist instalado não carrega a v$VERSAO"
  ok "instalado; bundle com a v$VERSAO; commit $COMMIT em .commit-instalado"
  # Só depois de conferir o instalado: até aqui o staging é a prova do que foi
  # enviado. Cada deploy deixava uma cópia inteira do código em /tmp.
  remoto "rm -rf $STAGING" || true
fi

# ---------------------------------------------------------------- 6. restart
azul "6. Restart"

if [ "$DRY_RUN" = "1" ]; then
  aviso "dry-run: reiniciaria otrs_web e otrs_api (e o executor só com fila vazia)"
else
  # `docker restart` NAO TROCA A IMAGEM. Ele reusa o container existente, que
  # fica preso a imagem com que foi CRIADO -- entao um deploy que muda o
  # `image:` do compose passa nos sete checks e nao troca nada. Aconteceu no
  # deploy da v1.52.0: os quatro containers seguiram na `cimg/python:3.11-browsers`
  # com o script dizendo "Pronto", porque o codigo vem do bind mount e funciona
  # igual nas duas imagens. Foi preciso ir olhar `docker inspect` para descobrir.
  #
  # Por isso: comparar a imagem do compose com a que cada container RODA, e
  # recriar quando diferirem. Recriar e mais invasivo que reiniciar (descarta a
  # camada gravavel, entao o `pip install` do arranque roda do zero), e por isso
  # so acontece quando e necessario.
  # RECONFERE AGORA se o executor está ocioso. A `FILA` do passo 2 foi lida
  # MINUTOS antes (backup, envio, instalação), e nesse meio um agendamento
  # pode ter começado. E fila vazia não basta: a consulta de status segura a
  # trava de automação SEM estar na fila. Reiniciar ali mata um Selenium
  # logado no OTRS e pula o logout do `finally` — sessão pendurada que trava
  # o próximo login (convenção 13).
  FILA="$(remoto "curl -s \"$URL_API/execucoes\"" || true)"
  TRAVA="$(remoto "test -e $REMOTO/logs/.automacao_em_andamento.json && echo ocupada" || true)"
  EXECUTOR_LIVRE=""
  [ "$FILA" = "[]" ] && [ -z "$TRAVA" ] && EXECUTOR_LIVRE="sim"

  IMAGEM_ALVO="$(grep -m1 -oE 'image: (otrsbot/[^[:space:]]+)' "$RAIZ/$COMPOSE_FONTE" | cut -d' ' -f2)"
  PRECISA_RECRIAR=""
  if [ -n "$IMAGEM_ALVO" ]; then
    for c in otrs_web otrs_api otrs_executor otrs_backup; do
      ATUAL="$(remoto "docker inspect -f '{{.Config.Image}}' $c 2>/dev/null")"
      [ "$ATUAL" != "$IMAGEM_ALVO" ] && PRECISA_RECRIAR="sim"
    done
  fi

  if [ -n "$PRECISA_RECRIAR" ]; then
    aviso "a imagem mudou para $IMAGEM_ALVO — recriando (restart nao trocaria)"
    if [ -n "$EXECUTOR_LIVRE" ]; then
      # Como se invoca o compose e DE QUEM sao os arquivos sai do perfil: no
      # ZimaOS o CLI nao acha `docker compose` e o /DATA/.docker e de root; na
      # VPS e o binario normal. O `$PERFIL` carrega o `--profile cutover`, sem
      # o qual o executor da VPS seria ignorado em silencio.
      raiz_remota "$COMPOSE_ENV $COMPOSE_BIN -f $REMOTO/docker-compose.yml $PERFIL up -d --force-recreate executor api web backup"
      ok "quatro containers recriados na imagem $IMAGEM_ALVO"
    else
      morrer "a imagem mudou mas o executor NAO esta ocioso (fila $FILA, trava ${TRAVA:-livre}). Recriar agora mataria um Selenium em voo.
   Espere a fila esvaziar e rode de novo."
    fi
  else
    raiz_remota "docker restart otrs_web otrs_api"
    if [ -n "$EXECUTOR_LIVRE" ]; then
      raiz_remota "docker restart otrs_executor otrs_backup"
      ok "executor e backup reiniciados (fila vazia e trava livre)"
    else
      aviso "executor ocupado (fila $FILA, trava ${TRAVA:-livre}) — preservado. Reinicie depois: docker restart otrs_executor"
    fi
  fi
  # SERVICO NOVO NO COMPOSE NAO NASCE DE `docker restart`.
  # O restart age sobre containers que JA EXISTEM, pelos nomes fixos acima.
  # Declarar um servico novo no docker-compose.yml e rodar o deploy copiava o
  # arquivo e nao criava nada -- o compose ficava certo no disco e errado na
  # maquina, calado. E a mesma familia do defeito da v1.52.1 (restart nao troca
  # imagem): o script dizia "Pronto" sobre algo que nao aconteceu.
  # Pares "servico container_name": o `up` precisa do nome do SERVICO, e a
  # checagem de existencia precisa do nome do CONTAINER. Sao coisas diferentes
  # neste compose e confundi-las foi o primeiro erro desta correcao.
  PARES="$(awk '/^ {4}[a-z_]+:[[:space:]]*$/ {svc=$1; sub(":","",svc)} /container_name:/ {print svc "=" $2}' "$RAIZ/$COMPOSE_FONTE")"
  FALTANDO_SVC=""
  FALTANDO_NOME=""
  for par in $PARES; do
    svc="${par%%=*}"; nome="${par#*=}"
    remoto "docker inspect -f '{{.State.Status}}' $nome >/dev/null 2>&1"       || { FALTANDO_SVC="$FALTANDO_SVC $svc"; FALTANDO_NOME="$FALTANDO_NOME $nome"; }
  done
  if [ -n "$FALTANDO_SVC" ]; then
    aviso "container(s) declarado(s) no compose que ainda nao existem:$FALTANDO_NOME"
    # SO os que faltam, nomeados. Um `up -d` sem argumento mexe em TODOS os
    # servicos -- inclusive o `watchdog`, que existe desde antes e foi criado
    # por `docker run`, fora do compose: o compose nao o reconhece como seu e
    # aborta com conflito de nome, deixando o deploy pela metade. Aconteceu no
    # primeiro deploy da v1.53.0.
    raiz_remota "$COMPOSE_ENV cd $REMOTO && $COMPOSE_BIN $PERFIL up -d --no-deps$FALTANDO_SVC"
    ok "criado(s):$FALTANDO_NOME"
  fi

  printf '   aguardando os containers subirem'
  for _ in $(seq 1 12); do printf '.'; sleep 5; done; echo
fi

# ---------------------------------------------------------------- 7. verificação
azul "7. Verificação"

if [ "$DRY_RUN" = "1" ]; then
  aviso "dry-run: conferiria versão, saúde, contagens e logs"
  echo; ok "plano completo — nada foi alterado"
  exit 0
fi

VERSAO_DEPOIS="$(remoto "curl -s \"$URL_API/openapi.json\"" | grep -o '"version":"[0-9.]*"' | head -1 | cut -d'"' -f4 || true)"
[ "$VERSAO_DEPOIS" = "$VERSAO" ] || morrer "a API responde v$VERSAO_DEPOIS, esperado v$VERSAO"
ok "versão $VERSAO_DEPOIS"

# A IMAGEM QUE CADA CONTAINER RODA, nao a que o compose pede. Sao coisas
# diferentes, e confundi-las foi o que deixou o deploy da v1.52.0 anunciar
# sucesso com os quatro containers ainda na imagem antiga: o `image:` novo
# estava no arquivo, o `docker restart` nao o aplicou, e todos os outros
# checks passaram porque o codigo vem do bind mount e roda igual nas duas.
#
# `morrer`, nao `aviso`: um deploy de imagem que nao trocou a imagem e um
# deploy que NAO ACONTECEU, e a pior forma disso e a que se anuncia pronta.
if [ -n "$IMAGEM_ALVO" ]; then
  DIVERGENTES=""
  for c in otrs_web otrs_api otrs_executor otrs_backup; do
    EM_USO="$(remoto "docker inspect -f '{{.Config.Image}}' $c 2>/dev/null")"
    [ "$EM_USO" = "$IMAGEM_ALVO" ] || DIVERGENTES="$DIVERGENTES $c($EM_USO)"
  done
  if [ -n "$DIVERGENTES" ]; then
    morrer "containers rodando imagem DIFERENTE da do compose ($IMAGEM_ALVO):$DIVERGENTES
   Recrie (restart nao basta):
     export DOCKER_CONFIG=/tmp/dockercfg-otrsbot && mkdir -p \$DOCKER_CONFIG
     $COMPOSE_BIN -f $REMOTO/docker-compose.yml $PERFIL up -d --force-recreate executor api web backup"
  fi
  ok "os quatro containers rodam $IMAGEM_ALVO"
fi

# Todo container declarado no compose precisa EXISTIR e estar de pe. Sem isto,
# um servico novo (ou um que morreu no arranque) passa despercebido e o script
# anuncia sucesso -- e o watchdog, que vigia por nome, registra "NAO EXISTE" e
# segue em frente sem alarmar ninguem.
AUSENTES=""
for c in $(grep -oE '^\s+container_name:\s*\S+' "$RAIZ/$COMPOSE_FONTE" | awk '{print $2}'); do
  EST="$(remoto "docker inspect -f '{{.State.Status}}' $c 2>/dev/null")"
  [ "$EST" = "running" ] || AUSENTES="$AUSENTES $c(${EST:-inexistente})"
done
if [ -n "$AUSENTES" ]; then
  morrer "container(s) declarado(s) no compose fora do ar:$AUSENTES"
fi
ok "todos os containers do compose estao de pe"

SAUDE="$(remoto "curl -s -o /dev/null -w '%{http_code}' localhost:4500/api/saude" || true)"
[ -n "$SAUDE" ] || SAUDE="(sem resposta)"
[ "$SAUDE" = "200" ] || aviso "/api/saude respondeu $SAUDE — veja os problemas em $URL_PAINEL/api/saude"
[ "$SAUDE" = "200" ] && ok "/api/saude 200"

# O portão do login, pela porta PUBLICADA. Sem isto, um deploy que quebrasse a
# autenticação subiria calado — e foi assim que o sistema ficou meses na
# internet aceitando POST /api/agendamentos de qualquer visitante. É `morrer`,
# não `aviso`: publicar o sistema aberto é pior que não publicar.
PORTAO="$(remoto "curl -s -o /dev/null -w '%{http_code}' 'localhost:4500/api/historico?limite=1'" || true)"
# Front fora do ar e front que recusa sao coisas diferentes, e a mensagem tem de
# distinguir: "O LOGIN NAO ESTA PROTEGENDO" e a frase mais grave deste script, e
# dispara-la por falta de resposta seria alarme falso no pior tom possivel --
# alguem correria atras de um furo de autenticacao que nao existe.
if [ -z "$PORTAO" ] || [ "$PORTAO" = "000" ]; then
  morrer "o front em localhost:4500 não respondeu — não foi possível verificar o portão do login"
fi
[ "$PORTAO" = "401" ] || morrer "/api/historico sem sessão respondeu $PORTAO, esperado 401 — O LOGIN NÃO ESTÁ PROTEGENDO"
ok "portão do login: 401 sem sessão"

HISTORICO_DEPOIS="$(remoto "curl -s \"$URL_API/historico?limite=500\"" | grep -o chamado_pai | wc -l | tr -d ' ' || true)"
[ "$HISTORICO_DEPOIS" = "$HISTORICO_ANTES" ] || morrer "histórico foi de $HISTORICO_ANTES para $HISTORICO_DEPOIS — RESTAURE o backup logs/historico.db.bak-v$VERSAO-$CARIMBO (pare o executor antes; veja o cabeçalho de scripts/restaurar_backup.py — o ensaio é o padrão)"
ok "histórico intacto: $HISTORICO_DEPOIS registros"

AGENDAMENTOS_DEPOIS="$(remoto "curl -s \"$URL_API/agendamentos\"" | grep -o '"id":' | wc -l | tr -d ' ' || true)"
[ "$AGENDAMENTOS_DEPOIS" = "$AGENDAMENTOS_ANTES" ] || aviso "agendamentos abertos: $AGENDAMENTOS_ANTES → $AGENDAMENTOS_DEPOIS"
ok "agendamentos abertos: $AGENDAMENTOS_DEPOIS"

# O hash do Vite usa o alfabeto base64url, que inclui `_` — sem ele na classe
# de caracteres, um bundle como `index-sU_hWmFl.js` não batia com a regex e o
# script abortava um deploy que, na verdade, tinha subido certo (aconteceu de
# verdade na v1.41.3: instalação e restart corretos, só a verificação falhou).
JS_SERVIDO="$(remoto "curl -s localhost:4500/ | grep -o 'assets/[a-zA-Z0-9._-]*\.js' | head -1" || true)"
# `grep -c` sai com código 1 quando a contagem é 0 — mesmo IMPRIMINDO "0". Sem
# o `head -1`, o `|| echo 0` duplicava a linha ("0\n0", duas linhas), e o teste
# numérico logo abaixo quebrava com "integer expression expected" em vez de
# simplesmente abortar com contagem zero.
BUNDLE_SERVIDO="$(remoto "curl -s localhost:4500/$JS_SERVIDO | grep -c $VERSAO" 2>/dev/null | head -1 || true)"
BUNDLE_SERVIDO="${BUNDLE_SERVIDO:-0}"
[ "$BUNDLE_SERVIDO" -ge 1 ] || morrer "o bundle servido ($JS_SERVIDO) não carrega a v$VERSAO — a tela vai acusar 'bundle desatualizado'"
ok "bundle servido é o da v$VERSAO"

ERROS="$(remoto "for c in otrs_api otrs_web otrs_executor otrs_backup; do docker logs --since 5m \$c 2>&1 | grep -iE 'traceback|modulenotfound|importerror|no space'; done" | head -5 || true)"
if [ -n "$ERROS" ]; then
  aviso "os logs têm erro:"; echo "$ERROS"
else
  ok "logs sem traceback/ModuleNotFound/no space"
fi

azul "Pronto — v$VERSAO no ar (de v$VERSAO_ANTES)"
echo "   Abra $URL_PAINEL e confira as abas (Troca de Postes, Notificações e Mutirões, Agendados, Histórico, Fechamento, Configurações, Changelog): o 200 não prova que a tela renderiza."
echo "   Rollback: os arquivos .bak-v$VERSAO-$CARIMBO estão em $REMOTO"
