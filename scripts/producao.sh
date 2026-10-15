#!/usr/bin/env bash
#
# Retrato do estado de produção. SOMENTE LEITURA — não instala, não reinicia,
# não grava nada. É a primeira coisa a rodar numa sessão, antes de concluir
# qualquer coisa sobre o sistema.
#
#     scripts/producao.sh
#
# Por que existe: eram sempre as mesmas cinco consultas, remontadas à mão, e
# uma delas tem uma pegadinha que se esquece — a API da VPS NÃO publica porta
# nenhuma (`curl localhost:4600` devolve 000). Quem precisa dela de fora do
# compose usa o IP do bridge, e esse IP MUDA A CADA RECREATE, então ele é
# resolvido na hora, toda vez. Guardá-lo em variável foi defeito de verdade no
# deploy.sh antes de ser corrigido.
#
# O HOST E A CHAVE SÃO OS MESMOS DO `deploy.sh`, de propósito, e há teste
# (`tests/test_deploy_alvos.py`) exigindo que os dois concordem. Dois arquivos
# apontando para máquinas diferentes é o erro que não se percebe: este aqui é
# só leitura, então o sintoma seria um retrato tranquilizador da máquina
# errada.
set -uo pipefail

SERVIDOR="${VPS_HOST:-ubuntu@64.181.186.81}"
CHAVE="${VPS_CHAVE:-/c/Users/Carlos/Desktop/CARLOS_VPS_SP01/ssh-key-2026-04-09.key}"
REMOTO="/home/ubuntu/otrs-bot"
PAINEL="https://bototrs.mapfiber.com.br"

azul()  { printf '\n\033[1;34m== %s\033[0m\n' "$*"; }
ok()    { printf '   \033[0;32mok\033[0m %s\n' "$*"; }
aviso() { printf '   \033[0;33m!!\033[0m %s\n' "$*"; }

remoto() { ssh -i "$CHAVE" -o BatchMode=yes -o ConnectTimeout=20 "$SERVIDOR" "$@"; }

# O IP do bridge, resolvido NO REMOTO a cada chamada. Ver o cabeçalho.
URL_API='$(docker inspect -f "{{range .NetworkSettings.Networks}}{{if .IPAddress}}{{.IPAddress}}{{end}}{{end}}" otrs_api | cut -c1-15):4600'

azul "Saúde (pelo hostname público, o caminho inteiro)"
CODIGO="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$PAINEL/api/saude" || true)"
CORPO="$(curl -s --max-time 20 "$PAINEL/api/saude" || true)"
if [ "$CODIGO" = "200" ]; then
  ok "HTTP 200 — Cloudflare, túnel, front, proxy e API responderam"
elif [ -z "$CODIGO" ] || [ "$CODIGO" = "000" ]; then
  aviso "o painel NÃO respondeu. Pode ser o túnel, o front ou a máquina."
else
  aviso "HTTP $CODIGO — o corpo abaixo diz o motivo (o Kuma não repassa isso)"
fi
if [ -n "$CORPO" ]; then
  printf '%s' "$CORPO" | python -c "
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print('   (resposta não é JSON)'); raise SystemExit
print('   ok=%s  versao=%s' % (d.get('ok'), d.get('versao')))
for p in d.get('problemas') or []:
    print('   PROBLEMA: %s' % p)
ex, disco, fila = d.get('executor') or {}, d.get('disco') or {}, d.get('fila') or {}
print('   executor: sinal ha %ss (teto %ss)' % (ex.get('ha_segundos'), ex.get('limite_segundos')))
print('   disco: %s%% (teto %s%%)   fila: atraso %smin (teto %smin)'
      % (disco.get('percentual'), disco.get('limite_percentual'),
         fila.get('maior_atraso_min'), fila.get('limite_min')))
b = d.get('backup') or {}
print('   backup local: ha %sh (teto %sh), %s chamados'
      % (b.get('ha_horas'), b.get('limite_horas'), b.get('chamados')))
err = d.get('agendamentos_com_erro') or {}
sem = d.get('chamados_sem_aviso') or {}
print('   agendamentos com erro: %s   chamados sem aviso: %s   vencidos: %s'
      % (err.get('quantidade'), sem.get('quantidade'), d.get('agendamentos_vencidos')))
" 2>/dev/null || aviso "não consegui interpretar a resposta"
fi

azul "Containers"
remoto 'docker ps --filter name=otrs --filter name=evolution --format "   {{.Names}}: {{.Status}}" | sort' \
  || aviso "não alcancei $SERVIDOR por SSH"

azul "Fila e agendamentos"
remoto "echo -n '   fila: '; curl -s --max-time 10 \"http://$URL_API/execucoes\"; echo" || true
remoto "curl -s --max-time 15 \"http://$URL_API/agendamentos\"" 2>/dev/null | python -c "
import json, sys
try:
    ags = json.load(sys.stdin)
except Exception:
    print('   (não consegui ler os agendamentos)'); raise SystemExit
if not ags:
    print('   nenhum agendamento aberto')
for a in ags[:8]:
    print('   #%-4s %s  %-10s %s' % (a.get('id'), (a.get('executar_em') or '')[:16],
                                     a.get('status'), a.get('cidade')))
if len(ags) > 8:
    print('   ... e mais %d' % (len(ags) - 8))
" 2>/dev/null || true

azul "Últimas execuções"
remoto 'docker logs --since 72h otrs_executor 2>&1 | grep -E "\[executor\] agendamento" | tail -5 | sed "s/^.*INFO - /   /"' \
  2>/dev/null || aviso "sem execuções nas últimas 72h, ou não alcancei o log"

azul "Erros recentes no executor"
# O `grep -c` sai 1 quando a contagem e ZERO, mesmo tendo impresso o "0" --
# a mesma armadilha que ja mordeu o BUNDLE_SERVIDO do deploy.sh. Sem o
# `|| true` DENTRO do comando remoto, o ssh herdava o 1 e o fallback colava um
# "?" depois do "0" que ja estava na saida.
ERROS="$(remoto 'docker logs --since 24h otrs_executor 2>&1 | grep -ciE "traceback|modulenotfound|importerror" || true' 2>/dev/null)"
ERROS="${ERROS:-?}"
if [ "$ERROS" = "0" ]; then
  ok "nenhum traceback nas últimas 24h"
else
  aviso "$ERROS linha(s) de erro nas últimas 24h — vale olhar o log"
fi

printf '\n   Painel: %s\n' "$PAINEL"
printf '   Nada aqui foi alterado: este script só lê.\n'
