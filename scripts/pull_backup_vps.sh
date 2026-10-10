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

puxar() {
  # --delete espelha a rotacao da VPS: quando la o 15o backup sai, aqui sai
  # tambem. Sem isso o destino cresceria para sempre e a retencao de 14 dias
  # seria mentira deste lado.
  rsync -az --delete \
    -e "ssh -i $CHAVE -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=20" \
    "$ORIGEM:" "$DESTINO/"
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
    0) log "copia conferida: integridade ok" ;;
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
