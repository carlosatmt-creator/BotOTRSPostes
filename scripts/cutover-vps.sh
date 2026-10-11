#!/usr/bin/env bash
#
# O CORTE: move a operação do ZimaOS para a VPS ARM. Fase 2 de
# `docs/migracao-vps.md`. Roda na MÁQUINA DE DESENVOLVIMENTO.
#
#     scripts/cutover-vps.sh --dry-run    # mostra o plano e não muda nada
#     scripts/cutover-vps.sh --confirmar  # executa
#
# Exige `--confirmar` explícito, diferente do `deploy.sh`. Um deploy repete
# algo feito dezenas de vezes; isto acontece uma vez e PARA a operação por
# alguns minutos. Um argumento a mais é barato perto de rodar sem querer.
#
# POR QUE EXISTE
# A Fase 2 estava escrita em prosa no plano, e o projeto já aprendeu que passo
# que se digita é passo que se esquece — foi exatamente por isso que o
# `deploy.sh` deixou de ser um runbook no CLAUDE.md. Aqui o custo do
# esquecimento é maior: os três riscos abaixo não avisam quando acontecem.
#
# OS TRÊS RISCOS, E ONDE CADA UM É TRATADO
#
# 1. O WATCHDOG RESSUSCITA O EXECUTOR (passo 2). `otrs-watchdog` vigia
#    `otrs_executor` com laço de 60s e só pergunta `.State.Running` — não
#    distingue "caiu" de "desliguei para migrar". Parar o executor sem parar o
#    watchdog antes devolve um segundo executor em até um minuto. Por isso ele
#    é o PRIMEIRO a parar, e a conferência espera uma volta inteira do laço:
#    "parou" não é evidência; "continuou parado depois de 70s" é.
#
# 2. DOIS EXECUTORES = CHAMADO DUPLICADO (passos 0 e 2).
#    `reivindicar_agendamento()` é um UPDATE condicional dentro de UM arquivo
#    SQLite e `adquirir_lock_automacao()` é um O_EXCL em UM diretório. Dois
#    hosts têm dois bancos e dois diretórios: as duas proteções valem zero.
#    Pior, `destravar_execucoes_interrompidas()` roda na subida do executor e
#    devolve todo `executando` para `pendente` — um agendamento em execução no
#    instante da cópia RESSUSCITA do outro lado. Daí as pré-condições: fila
#    vazia, nada em `executando`, nada vencido.
#
# 3. OS CAMINHOS `/app` ESTÃO DENTRO DO BANCO (coberto por teste). 61 registros
#    guardam `/app/agendamentos_anexos/...` em `arquivos_json`, e o executor
#    filtra por `os.path.isfile()` sobre a string literal. Montar em outro
#    lugar faz o anexo sumir do chamado SEM erro nenhum. O
#    `test_todo_servico_com_codigo_monta_em_app` trava isso nos dois composes.
#
# O QUE ELE NÃO FAZ, DE PROPÓSITO
# - não mexe na entrada pública (o `bototrs` segue apontando para o ZimaOS até
#   você repontar no painel da Cloudflare — é o rollback mais barato que existe);
# - não resolve o WhatsApp: `EVOLUTION_API_URL` continua apontando para
#   `127.0.0.1:4100`, que na VPS não existe. É a Fase 3, e o aviso sai no fim;
# - não apaga NADA no ZimaOS. Os containers ficam parados e o banco intacto,
#   que é o que torna o rollback possível.
set -euo pipefail

ZIMA="${ZIMAOS_HOST:-carlos@10.10.10.10}"
ZIMA_CHAVE="${ZIMAOS_CHAVE:-$HOME/.ssh/zimaos_actual}"
ZIMA_DIR="/DATA/AppData/otrs-bot"

VPS="${VPS_HOST:-ubuntu@64.181.186.81}"
VPS_CHAVE="${VPS_CHAVE:-/c/Users/Carlos/Desktop/CARLOS_VPS_SP01/ssh-key-2026-04-09.key}"
VPS_DIR="/home/ubuntu/otrs-bot"

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CARIMBO="$(date +%Y%m%d-%H%M%S)"
LOCAL="/tmp/cutover-$CARIMBO"

MODO="${1:-}"
case "$MODO" in
  --dry-run)   DRY_RUN=1 ;;
  --confirmar) DRY_RUN=0 ;;
  *) echo "uso: $0 --dry-run | --confirmar" >&2; exit 2 ;;
esac

azul()   { printf '\n\033[1;34m== %s\033[0m\n' "$*"; }
ok()     { printf '   \033[0;32mok\033[0m %s\n' "$*"; }
aviso()  { printf '   \033[0;33m!!\033[0m %s\n' "$*"; }
morrer() { printf '\n\033[0;31mABORTADO: %s\033[0m\n' "$*" >&2; exit 1; }
faria()  { [ "$DRY_RUN" = "1" ] && { aviso "dry-run: $*"; return 0; }; return 1; }

# DOCKER_CONFIG gravavel: o config padrao do ZimaOS (/DATA/.docker) nao e
# legivel pelo usuario, e o CLI cospe um WARNING em toda chamada. Ruido que
# se acostuma a ignorar e ruido que esconde a mensagem seguinte.
zima() { ssh -i "$ZIMA_CHAVE" -o BatchMode=yes -o ConnectTimeout=20 "$ZIMA" "export DOCKER_CONFIG=/tmp/dockercfg-otrsbot; mkdir -p \$DOCKER_CONFIG; $*"; }
vps()  { ssh -i "$VPS_CHAVE"  -o BatchMode=yes -o ConnectTimeout=20 "$VPS"  "$@"; }

# As cinco contagens, não uma. O `deploy.sh` confere só `chamados`, e está
# certo para um deploy — lá o banco não se move. Numa MIGRAÇÃO isso é cego:
# perder `usuarios` passaria batido e ninguém entraria no painel; perder
# `agendamentos` perderia chamados que ainda nem foram abertos.
TABELAS="chamados agendamentos usuarios sessoes notificacoes_enviadas"

contagens_de() {  # $1 = host (zima|vps), $2 = caminho do .db DENTRO do container
  local exec_em="$1" caminho="$2" sql="" t
  for t in $TABELAS; do sql="$sql SELECT '$t', COUNT(*) FROM $t;"; done
  $exec_em "docker exec -i -w /app otrs_api python -c \"
import sqlite3
c = sqlite3.connect('file:$caminho?mode=ro', uri=True)
for t in '$TABELAS'.split():
    print(t, c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0])
\""
}

# ---------------------------------------------------------------- 0. portões
azul "0. Pré-condições (qualquer uma falha = nada acontece)"

[ -n "$(git -C "$RAIZ" status --porcelain -- . ':!.claude')" ] \
  && morrer "há mudanças não commitadas; o cutover tem que sair de um commit conhecido"
COMMIT="$(git -C "$RAIZ" rev-parse --short HEAD)"
ok "commit $COMMIT"

zima "echo ok" >/dev/null 2>&1 || morrer "não alcanço o ZimaOS ($ZIMA)"
vps  "echo ok" >/dev/null 2>&1 || morrer "não alcanço a VPS ($VPS)"
ok "os dois hosts respondem"

# Risco 2: nada pode estar em voo quando o banco for copiado.
FILA="$(zima "curl -s localhost:4600/execucoes")"
[ "$FILA" = "[]" ] || morrer "a fila do ZimaOS NÃO está vazia ($FILA). Espere esvaziar."
ok "fila vazia"

EXECUTANDO="$(zima "docker exec -i -w /app otrs_api python -c \"
import sqlite3
c = sqlite3.connect('file:/app/logs/historico.db?mode=ro', uri=True)
print(c.execute(\\\"SELECT COUNT(*) FROM agendamentos WHERE status='executando'\\\").fetchone()[0])
\"")"
[ "$EXECUTANDO" = "0" ] || morrer "há $EXECUTANDO agendamento(s) em 'executando'. Copiar agora ressuscitaria a execução na VPS."
ok "nenhum agendamento em 'executando'"

VENCIDOS="$(zima "curl -s localhost:4500/api/saude" | grep -o '"agendamentos_vencidos":[0-9]*' | cut -d: -f2)"
[ "${VENCIDOS:-1}" = "0" ] || morrer "há $VENCIDOS agendamento(s) vencido(s); resolva antes de cortar"
ok "nenhum agendamento vencido"

vps "docker image inspect otrsbot/py311-chromium:154 >/dev/null 2>&1" \
  || morrer "a imagem otrsbot/py311-chromium:154 não existe na VPS"
ok "imagem presente na VPS"

# ---------------------------------------------------------------- 1. estado ANTES
azul "1. Estado ANTES (é o que transforma 'parece que foi' em verificação)"
ANTES="$(contagens_de zima /app/logs/historico.db)"
printf '%s\n' "$ANTES" | sed 's/^/   /'
echo "$ANTES" > "$LOCAL.antes" 2>/dev/null || { mkdir -p "$(dirname "$LOCAL")"; echo "$ANTES" > "$LOCAL.antes"; }

# ---------------------------------------------------------------- 2. parar o ZimaOS
azul "2. Parar o ZimaOS — o GUARDA antes dos GUARDADOS"

if ! faria "pararia otrs-watchdog e depois os quatro containers"; then
  zima "docker stop otrs-watchdog" >/dev/null
  [ "$(zima "docker inspect -f '{{.State.Running}}' otrs-watchdog")" = "false" ] \
    || morrer "o watchdog não parou"
  ok "watchdog parado"

  # Uma volta INTEIRA do laço (INTERVALO=60). Sem esta espera, "parou" seria a
  # única evidência -- e a pergunta não é se ele parou, é se CONTINUA parado
  # depois de o laço ter tido a chance de agir.
  printf '   aguardando uma volta do laço do watchdog (70s)'
  for _ in $(seq 1 14); do printf '.'; sleep 5; done; echo
  [ "$(zima "docker inspect -f '{{.State.Running}}' otrs-watchdog")" = "false" ] \
    || morrer "o watchdog voltou sozinho — há outro vigia que não conhecemos"
  ok "watchdog continua parado depois de uma volta do laço"

  zima "docker stop otrs_executor otrs_web otrs_api otrs_backup" >/dev/null
  ok "os quatro containers do ZimaOS parados"
fi

# ---------------------------------------------------------------- 3. copiar o banco
azul "3. Copiar o banco — por sqlite3.backup(), nunca cp"

if ! faria "copiaria o banco e os arquivos gitignored para a VPS"; then
  # O `otrs_api` está parado; sobe um container descartável só para a cópia.
  zima "docker run --rm -v $ZIMA_DIR:/app otrsbot/py311-chromium:154 python -c \"
import sqlite3
o = sqlite3.connect('file:/app/logs/historico.db?mode=ro', uri=True)
d = sqlite3.connect('/app/logs/.cutover.db')
o.backup(d); d.close(); o.close()
c = sqlite3.connect('file:/app/logs/.cutover.db?mode=ro', uri=True)
assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
print('integrity_check ok')
\"" | sed 's/^/   /'

  mkdir -p "$LOCAL"
  scp -q -i "$ZIMA_CHAVE" "$ZIMA:$ZIMA_DIR/logs/.cutover.db" "$LOCAL/historico.db"
  scp -q -i "$ZIMA_CHAVE" "$ZIMA:$ZIMA_DIR/.env" "$ZIMA:$ZIMA_DIR/notificacoes.json" \
      "$ZIMA:$ZIMA_DIR/cidades.json" "$LOCAL/"
  scp -q -r -i "$ZIMA_CHAVE" "$ZIMA:$ZIMA_DIR/agendamentos_anexos" "$LOCAL/anexos"

  MD5_ORIGEM="$(md5sum "$LOCAL/historico.db" | cut -d' ' -f1)"
  scp -q -i "$VPS_CHAVE" "$LOCAL/historico.db" "$VPS:$VPS_DIR/logs/historico.db"
  scp -q -i "$VPS_CHAVE" "$LOCAL/notificacoes.json" "$LOCAL/cidades.json" "$VPS:$VPS_DIR/"
  scp -q -i "$VPS_CHAVE" "$LOCAL"/anexos/* "$VPS:$VPS_DIR/agendamentos_anexos/" 2>/dev/null || true
  MD5_DESTINO="$(vps "md5sum $VPS_DIR/logs/historico.db" | cut -d' ' -f1)"
  [ "$MD5_ORIGEM" = "$MD5_DESTINO" ] || morrer "md5 do banco diferente: $MD5_ORIGEM != $MD5_DESTINO"
  ok "banco copiado, md5 confere ($MD5_ORIGEM)"

  # O `.env` vai por último e com aviso: ele carrega a senha do OTRS, e uma
  # linha dele (EVOLUTION_API_URL) só faz sentido no ZimaOS.
  scp -q -i "$VPS_CHAVE" "$LOCAL/.env" "$VPS:$VPS_DIR/.env"
  # DUAS LINHAS DO .env SÓ FAZEM SENTIDO NO ZimaOS, e vêm junto na cópia:
  #
  # - OTRS_BOT_SEM_EXECUTOR: variável MORTA desde a v1.34.0. Num host novo ela
  #   PARECE um interruptor de segurança — alguém leria "SEM_EXECUTOR=1" e
  #   concluiria que o executor está desligado por configuração. Está desligado
  #   pelo `profiles` do compose, não por ela.
  #
  # - EVOLUTION_API_URL: no ZimaOS é 127.0.0.1:4100 porque lá tudo compartilha
  #   o netns do host. Aqui, com rede bridge, 127.0.0.1 seria o PRÓPRIO
  #   container do executor — e o WhatsApp falharia calado a cada chamado,
  #   acendendo a sexta causa de 503. Vai para o IP do ZimaOS pelo túnel
  #   WireGuard (ver `docs/migracao-vps.md`, Fase 3).
  #
  # Sem este `sed`, o cutover DESFAZ a Fase 3 sem avisar: é o tipo de regressão
  # que só aparece no primeiro chamado criado depois do corte.
  vps "sed -i -e '/^OTRS_BOT_SEM_EXECUTOR/d'                 -e 's|^EVOLUTION_API_URL=.*|EVOLUTION_API_URL=http://10.10.10.10:4100|'                 $VPS_DIR/.env; chmod 600 $VPS_DIR/.env"
  EVO="$(vps "grep '^EVOLUTION_API_URL=' $VPS_DIR/.env")"
  case "$EVO" in
    *127.0.0.1*) morrer "o .env da VPS ficou com EVOLUTION_API_URL em loopback: $EVO" ;;
    *10.10.10.10:4100*) ok ".env ajustado para a VPS ($EVO)" ;;
    *) aviso "EVOLUTION_API_URL inesperado: $EVO" ;;
  esac
  ok ".env e notificacoes.json no lugar (os dois são gitignored e o deploy nunca os leva)"
fi

# ------------------------------------------------- 3b. o CÓDIGO, que o corte
#                                                         de 11/10 esqueceu
azul "3b. Sincronizar o código (o cutover de 11/10/2026 não fazia isto)"

# O primeiro cutover rodou com a VPS servindo v1.52.2 enquanto o repositório
# estava em v1.53.1 — porque este script copiava banco e segredos e supunha
# que a cópia da Fase 1 ainda estivesse atual. Não estava: a Fase 1 copiou no
# commit 41c9a92 e três versões subiram depois.
#
# Naquele caso NENHUM código de aplicação havia mudado (só ferramenta, teste e
# documentação), então não houve risco de comportamento — mas o `VERSION`
# ficou mentindo e a aba Changelog serviu conteúdo velho. E a próxima vez pode
# não ter essa sorte.
#
# O `docker-compose.yml` fica DE FORA da cópia: na VPS vale o
# `docker-compose.vps.yml`, com a exposição declarada e o executor atrás de
# `profiles`. Sobrescrever com o do ZimaOS traria `network_mode: host` de volta
# para uma máquina de IP público.
if ! faria "copiaria o código do commit atual para a VPS"; then
  ARQUIVOS_RAIZ="VERSION api.py web_server.py executor_main.py CHANGELOG.md CLAUDE.md README.md tasks.md spec.md discovery-notes.md env.example pytest.ini requirements-api.txt requirements-core.txt requirements-dev.txt requirements-web.txt"
  ( cd "$RAIZ" && scp -q -i "$VPS_CHAVE" $ARQUIVOS_RAIZ "$VPS:$VPS_DIR/" )
  scp -q -i "$VPS_CHAVE" "$RAIZ"/core/*.py "$VPS:$VPS_DIR/core/"
  scp -q -i "$VPS_CHAVE" "$RAIZ"/scripts/*.py "$RAIZ"/scripts/*.sh "$RAIZ"/scripts/*.txt "$VPS:$VPS_DIR/scripts/" 2>/dev/null || true
  scp -q -r -i "$VPS_CHAVE" "$RAIZ/web/dist" "$VPS:$VPS_DIR/web/"
  echo "$COMMIT" | vps "cat > $VPS_DIR/.commit-instalado"
  ok "código do commit $COMMIT na VPS (compose preservado)"
fi

# ---------------------------------------------------------------- 4. conferir
azul "4. Conferir as CINCO contagens (o deploy.sh confere uma; migração é outra coisa)"

if ! faria "compararia as cinco contagens entre os dois hosts"; then
  DEPOIS="$(contagens_de vps /app/logs/historico.db)"
  printf '%s\n' "$DEPOIS" | sed 's/^/   /'
  if [ "$ANTES" != "$DEPOIS" ]; then
    printf '\n   ANTES:\n%s\n   DEPOIS:\n%s\n' "$ANTES" "$DEPOIS" >&2
    morrer "as contagens divergem. NADA foi iniciado na VPS; o ZimaOS está parado e intacto."
  fi
  ok "as cinco contagens batem"
fi

# ---------------------------------------------------------------- 5. subir
azul "5. Subir o executor na VPS (e só agora)"

if ! faria "subiria api, web, backup e o executor (--profile cutover)"; then
  vps "cd $VPS_DIR && docker compose up -d api web backup && docker compose --profile cutover up -d executor" \
    | sed 's/^/   /'
  printf '   aguardando o executor dar o primeiro sinal'
  for _ in $(seq 1 24); do
    SINAL="$(vps "curl -s localhost:4500/api/saude" | grep -o '"ha_segundos":[0-9]*' | cut -d: -f2 || true)"
    [ -n "${SINAL:-}" ] && break
    printf '.'; sleep 5
  done; echo
  [ -n "${SINAL:-}" ] || morrer "o executor da VPS não deu sinal de vida"
  ok "executor vivo (último sinal há ${SINAL}s)"

  # O WhatsApp é best-effort e NUNCA derruba a criação de chamado (convenção
  # 12) — por isso ele falharia CALADO. Conferir aqui é a diferença entre
  # descobrir agora e descobrir no primeiro chamado que nasce sem aviso.
  ALCANCE="$(vps "docker run --rm --network otrsbot_interna otrsbot/py311-chromium:154 python -c \"
import urllib.request as u
try: print(u.urlopen('http://10.10.10.10:4100/', timeout=8).getcode())
except Exception as e: print(getattr(e, 'code', type(e).__name__))
\"" 2>/dev/null)"
  if [ "$ALCANCE" = "404" ]; then
    ok "o executor alcança a Evolution pelo túnel (404 é a raiz dela respondendo)"
  else
    aviso "o executor NÃO alcançou a Evolution (devolveu '$ALCANCE'). O chamado será criado mesmo assim, mas o aviso de WhatsApp vai falhar e acender a sexta causa de 503."
  fi
fi

# ---------------------------------------------------------------- 6. verificar
azul "6. Verificação"

if ! faria "conferiria saúde, portão e contagens pela VPS"; then
  SAUDE="$(vps "curl -s -o /dev/null -w '%{http_code}' localhost:4500/api/saude")"
  [ "$SAUDE" = "200" ] && ok "/api/saude 200" || aviso "/api/saude respondeu $SAUDE — leia os problemas"

  PORTAO="$(vps "curl -s -o /dev/null -w '%{http_code}' 'localhost:4500/api/historico?limite=1'")"
  [ "$PORTAO" = "401" ] || morrer "o portão do login respondeu $PORTAO, esperado 401"
  ok "portão do login: 401 sem sessão"

  # A VERSÃO que a VPS serve tem que ser a deste commit. É a mesma conferência
  # que o `deploy.sh` faz, e ela existe porque já falhou: o corte de 11/10
  # deixou a VPS em v1.52.2 com o repositório em v1.53.1, e ninguém notou até
  # alguém ler o bundle à mão.
  VERSAO_VPS="$(vps "cat $VPS_DIR/VERSION 2>/dev/null" | tr -d ' 
')"
  VERSAO_REPO="$(tr -d ' 
' < "$RAIZ/VERSION")"
  [ "$VERSAO_VPS" = "$VERSAO_REPO" ]     || morrer "a VPS está na v$VERSAO_VPS e o repositório na v$VERSAO_REPO"
  ok "versão na VPS: $VERSAO_VPS"
fi

azul "Pronto — a operação está na VPS"
cat <<'FIM'
   FALTA, e NÃO é automático:
     1. Repontar `bototrs.mapfiber.com.br` para o túnel da VPS, no painel da
        Cloudflare. Até fazer isso, a equipe continua vendo o ZimaOS (parado).
        É também o rollback mais barato: uma edição no painel desfaz.
     2. Conferir que o monitor #5 do Kuma da VPS ficou VERDE. Ele estava
        vermelho com razão — /api/saude devolvia 503 porque o executor não
        rodava. Se seguir vermelho depois do corte, é problema de verdade.
     3. O aviso de WhatsApp passa a depender da internet de Patos: a Evolution
        continua no ZimaOS e é alcançada pelo túnel (Fase 3, já aplicada). O
        CHAMADO deixa de depender, que é o ganho deste corte. Se o link de lá
        cair, o chamado nasce e o supervisor não é avisado — sexta causa de 503.

   ROLLBACK (nada foi apagado no ZimaOS):
     ssh ZimaOS "docker start otrs_api otrs_web otrs_backup otrs_executor"
     ssh VPS    "cd ~/otrs-bot && docker compose stop executor"
     e só então: docker start otrs-watchdog
   O watchdog volta por ÚLTIMO, pelo mesmo motivo que parou primeiro.
FIM
