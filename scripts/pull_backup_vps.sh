#!/bin/sh
# Puxa para o ZimaOS os backups que a VPS ARM produz, e CONFERE o que chegou.
#
# POR QUE PUXAR, E NAO EMPURRAR
# Medido em 10/10/2026: ZimaOS -> 64.181.186.81:22 esta aberto; o caminho
# inverso nao. O ZimaOS publica para a internet por tunel Cloudflare de SAIDA
# e nao expoe porta TCP nenhuma. Entao quem inicia a conexao e o ZimaOS.
#
# POR QUE ISSO EXISTE
# Na VPS o backup roda, mas grava no MESMO volume do banco. No ZimaOS a regra
# sempre foi "outro disco fisico, porque backup no mesmo disco nao cobre o
# disco morrer". A VPS nao tem contraparte disso: tem um volume so, e ele e um
# OCI Block Volume -- gerenciado e replicado, nao um prato girando. A regra
# original muda de forma, e a cobertura honesta e em duas camadas:
#
#   1. rotacao local na VPS (servico `backup` do docker-compose.vps.yml), que
#      cobre engano de operacao e corrupcao -- que e o que mais acontece;
#   2. ESTA copia para os 884 GB do HDD-Storage, que cobre perder a instancia
#      inteira. E ela nao e hipotetica: a shape e VM.Standard.A1.Flex 4/23Gi,
#      exatamente a cota Always Free da Oracle, com recuperacao de instancia
#      ociosa como politica do fornecedor.
#
# Sem a camada 2, isto seria backup no mesmo lugar do dado -- e a degradacao
# precisa ser declarada, nunca silenciosa.
#
# A CHAVE E RESTRITA, E ISSO FOI PROVADO
# A chave `~/.ssh/vps_backup_pull` do ZimaOS esta no authorized_keys da VPS
# com `command="/usr/bin/rrsync -ro /home/ubuntu/otrs-bot-backups",restrict`.
# Verificado em 10/10:
#   - abrir shell com ela -> "rrsync error: SSH_ORIGINAL_COMMAND does not run rsync"
#   - ler o .env da VPS   -> caminho aprisionado dentro do diretorio de backup
# Ou seja: mesmo que o ZimaOS seja comprometido, essa chave le 14 arquivos de
# backup e nada mais. `restrict` ainda desliga port forwarding, agente, pty e X11.
#
# ONDE ELE RODA
# Pelo servico `backup_vps` do `docker-compose.yml`. Container, e nao cron,
# pelo mesmo motivo de todo o resto deste projeto: a raiz do ZimaOS e imutavel
# e `/var` e tmpfs -- crontab some num reboot sem avisar ninguem.
set -eu

ORIGEM="${OTRS_VPS_ORIGEM:-ubuntu@64.181.186.81}"
CHAVE="${OTRS_VPS_CHAVE:-/chaves/vps_backup_pull}"
DESTINO="${OTRS_VPS_DESTINO:-/backups-vps}"
# O caminho do destino VISTO PELO HOST. Precisa existir separado porque a
# conferencia roda `docker run -v`, e quem interpreta esse -v e o daemon do
# host, nao este container: passar "$DESTINO" ali faz o daemon tentar criar
# /backups-vps na raiz dele, que e imutavel no ZimaOS. Custou o primeiro ciclo
# deste container.
DESTINO_HOST="${OTRS_VPS_DESTINO_HOST:-/media/HDD-Storage/backups/otrs-bot-vps}"
INTERVALO_H="${OTRS_VPS_PULL_INTERVALO_H:-24}"
IMAGEM_SQLITE="${OTRS_VPS_IMAGEM:-otrsbot/py311-chromium:154}"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') [pull-vps] $*"; }

SSH_RSYNC="ssh -i $CHAVE -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=20"

# Quantos .db a ORIGEM precisa ter para o espelho poder apagar do destino. A
# VPS guarda 14; abaixo de metade, alguma coisa deu errado la (pasta esvaziada,
# volume remontado vazio), e espelhar isso apagaria a copia boa daqui na rodada
# seguinte - justo a copia que existe para o dia em que a VPS some.
MINIMO_NA_ORIGEM="${OTRS_VPS_MINIMO_NA_ORIGEM:-7}"

puxar() {
  # `|| return 1`: sem listar a origem nao se sabe se e seguro apagar, e a
  # rodada ja trata o retorno 1 como falha (destino preservado).
  LISTA="$(rsync --list-only -e "$SSH_RSYNC" "$ORIGEM:")" || return 1
  NA_ORIGEM="$(echo "$LISTA" | awk '$1 !~ /^d/ && $NF ~ /\.db$/ { n++ } END { print n + 0 }')"

  if [ "$NA_ORIGEM" -ge "$MINIMO_NA_ORIGEM" ]; then
    # --delete espelha a rotacao da VPS: quando la o 15o backup sai, aqui sai
    # tambem. Sem isso o destino cresceria para sempre e a retencao de 14 dias
    # seria mentira deste lado.
    rsync -az --delete -e "$SSH_RSYNC" "$ORIGEM:" "$DESTINO/"
  else
    # Sem --delete: ainda traz o que houver de novo, mas NAO apaga nada. E a
    # rodada falha de proposito (sem o aviso ao Kuma): quem estiver olhando
    # precisa saber que a origem esta anormal.
    log "ATENCAO: so $NA_ORIGEM arquivo(s) .db na origem (minimo $MINIMO_NA_ORIGEM) -- NADA sera apagado do destino"
    rsync -az -e "$SSH_RSYNC" "$ORIGEM:" "$DESTINO/" || true
    return 1
  fi
}

# Copiar nao e verificar. O `scripts/backup_historico.py` ja segue essa regra
# do lado de la (integrity_check + contagem antes de rotacionar); do lado de
# ca, um arquivo truncado no meio da rede chegaria com tamanho plausivel e
# so falharia no dia da restauracao -- que e o pior dia possivel para
# descobrir. Usa a imagem do projeto porque o host do ZimaOS nao tem python
# com sqlite3 garantido.
conferir() {
  docker run --rm -v "$DESTINO_HOST:/v:ro" "$IMAGEM_SQLITE" python -c "
import glob, os, sqlite3, sys
arquivos = sorted(glob.glob('/v/*.db'))
if not arquivos:
    print('  NENHUM .db no destino'); sys.exit(1)
ruins = 0
for caminho in arquivos:
    try:
        c = sqlite3.connect('file:' + caminho + '?mode=ro', uri=True)
        ok = c.execute('PRAGMA integrity_check').fetchone()[0]
        n = c.execute('SELECT COUNT(*) FROM chamados').fetchone()[0]
        if ok != 'ok' or n <= 0:
            ruins += 1
            print('  RUIM', os.path.basename(caminho), ok, n)
    except Exception as e:
        ruins += 1
        print('  ILEGIVEL', os.path.basename(caminho), e)
mais_novo = os.path.basename(arquivos[-1])
print(f'  {len(arquivos)} arquivo(s), {ruins} com problema; mais recente: {mais_novo}')
sys.exit(1 if ruins else 0)
"
}

# O AVISO DE VIDA, e ele atesta UMA coisa só: que uma cópia chegou e passou
# no `integrity_check`. Por isso é chamado no desfecho 0 e em nenhum outro --
# avisar depois de um rsync que copiou lixo seria pior que não avisar, porque
# transformaria o monitor num carimbo de qualidade que ele não tem.
#
# É detecção por AUSÊNCIA: o Kuma não pergunta nada: ele espera. Sem ping
# dentro de 30h (o mesmo teto de `BACKUP_MAX_H` em `core/saude.py`, ciclo de
# 24h mais folga), ele acusa. É a forma certa para trabalho periódico, porque
# cobre o caso que um check de porta não cobre -- o container vivo e o rsync
# parado.
#
# Por que este arquivo e não a saúde da VPS: o `/api/saude` lê o marcador que
# o container `otrs_backup` escreve em `logs/`, ou seja, a cópia LOCAL da VPS.
# A cópia fora do site tem o seu próprio marcador, neste disco, e ninguém o
# lia. Era o único ponto de perda silenciosa que sobrava: o ZimaOS cair ou o
# rsync quebrar não acusava em lugar nenhum, e a descoberta viria no dia em
# que o backup fosse preciso.
#
# BEST-EFFORT, como o WhatsApp: a URL ausente, o Kuma fora do ar ou um 404 não
# podem derrubar o backup. Backup feito e não avisado é muito melhor que
# backup não feito -- e o inverso do `|| true` aqui seria trocar o dado pelo
# aviso sobre o dado.
PUSH_URL_ARQ="${OTRS_PUSH_URL_ARQ:-/backups-vps/.kuma-push-url}"

avisar_kuma() {
  [ -r "$PUSH_URL_ARQ" ] || return 0
  URL="$(grep -m1 '^https\?://' "$PUSH_URL_ARQ" 2>/dev/null || true)"
  [ -n "$URL" ] || return 0
  if curl -fsS --max-time 15 -o /dev/null "$URL" 2>/dev/null; then
    log "Kuma avisado: copia verificada"
  else
    # A URL NUNCA entra no log: ela carrega o token.
    log "nao consegui avisar o Kuma (backup esta feito e conferido assim mesmo)"
  fi
}

rodada() {
  if puxar; then
    log "rsync ok"
  else
    log "FALHA no rsync (codigo $?) -- destino preservado, nada foi apagado"
    return 1
  fi
  # TRES desfechos, nao dois. Confundir "nao consegui verificar" com "o arquivo
  # esta ruim" tornaria uma corrupcao de verdade indistinguivel de um erro de
  # configuracao -- e foi exatamente o que a primeira versao deste script fez,
  # anunciando integridade RUIM quando o que falhara era o `docker run`.
  SAIDA="$(conferir 2>&1)"; CODIGO=$?
  echo "$SAIDA" | sed 's/^/    /'
  case "$CODIGO" in
    0) log "copia conferida: integridade ok"; avisar_kuma ;;
    1) # Nao apaga nada: backup suspeito vale mais que nenhum, e apagar o bom
       # para dar lugar ao ruim e o pior desfecho -- mesma regra do
       # `backup_historico.py`.
       log "ATENCAO: ha arquivo com integridade RUIM no destino"; return 1 ;;
    *) log "ATENCAO: NAO CONSEGUI VERIFICAR (codigo $CODIGO) -- a copia pode estar boa ou ruim, e ninguem sabe qual"
       return 1 ;;
  esac
}

log "origem=$ORIGEM destino=$DESTINO intervalo=${INTERVALO_H}h"
if [ "${1:-}" = "--laco" ]; then
  while true; do
    rodada || log "rodada terminou com problema; tentando de novo em ${INTERVALO_H}h"
    sleep "$((INTERVALO_H * 3600))"
  done
else
  rodada
fi
