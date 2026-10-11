#!/bin/sh
# Watchdog dos containers do BotOTRSPostes e do que ele depende para avisar.
#
# ONDE ELE MORA, E POR QUE NAO E AQUI
# No servidor este arquivo NAO fica junto do resto do codigo: ele vive em
# `/DATA/AppData/otrs-watchdog/watchdog.sh`, montado no container como
# `/watchdog`. Tem que ser fora de `/DATA/AppData/otrs-bot` porque o watchdog
# precisa continuar de pe justamente quando aquele diretorio estiver sendo
# trocado por um deploy. O `scripts/deploy.sh` NAO o copia -- de proposito.
# Para instalar ou atualizar (do diretorio do projeto, na maquina de
# desenvolvimento):
#
#     ssh -i ~/.ssh/zimaos_actual carlos@10.10.10.10 "mkdir -p /DATA/AppData/otrs-watchdog"
#     scp -i ~/.ssh/zimaos_actual scripts/otrs-watchdog.sh \
#         carlos@10.10.10.10:/DATA/AppData/otrs-watchdog/watchdog.sh
#     ssh -i ~/.ssh/zimaos_actual carlos@10.10.10.10 \
#         "chmod +x /DATA/AppData/otrs-watchdog/watchdog.sh && docker restart otrs-watchdog"
#
# ELE RODA NO ZimaOS, E SO LA. A VPS nao tem watchdog, e isso e decisao: o
# defeito que justificou este script foi do dockerd DESTE box depois de uma
# queda de energia (ver abaixo), e la o `restart: unless-stopped` nao tem esse
# historico. Alem disso o executor morto na VPS ja vira 503 em `/api/saude`
# ("executor sem sinal"), que o Kuma le e o Telegram entrega. Se um dia a VPS
# precisar de um, a lista dela e OUTRA -- copiar esta para la reintroduziria o
# problema que o bloco do `ALVOS` descreve, ao contrario.
#
# O container em si esta declarado como o servico `watchdog` no
# `docker-compose.yml`, e foi criado com o equivalente em `docker run`.
#
# POR QUE EXISTE
# Em 16/08/2026 uma queda de energia de 33 segundos (06:33:31 -> 06:34:04)
# reiniciou o ZimaOS. No arranque, o dockerd estourou o timeout do systemd
# ("docker.service: Failed with result 'timeout'") e o segundo dockerd passou
# cinco minutos preso num laco de limpeza de endpoints de rede orfaos
# ("Unable to complete atomic operation, key modified"). Nesse meio-tempo os
# quatro containers do OTRS foram marcados Exited(255) e o `restart:
# unless-stopped` NUNCA chegou a ser exercido -- `RestartCount=0` nos quatro.
# Os demais containers do box (inclusive o cloudflared-watchdog) voltaram
# normalmente as 06:39, depois que o dockerd assentou; so os do OTRS ficaram
# para tras. Resultado: 8h30 fora do ar, ate alguem olhar o alerta.
#
# Ou seja: a politica de restart do Docker NAO e suficiente neste box. Isto e
# a rede de seguranca abaixo dela.
#
# POR QUE E UM CONTAINER, E NAO CRON
# `/var` e tmpfs neste ZimaOS: crontab some no reboot. A raiz e imutavel, entao
# `/etc/cron.d` tambem nao sobrevive a atualizacao do sistema. O unico lugar
# que persiste e `/DATA`. Mesmo padrao ja provado pelo `cloudflared-watchdog`.
#
# REGRA QUE NAO PODE CAIR
# Este script SO INICIA container parado. Ele NUNCA reinicia container que
# esta de pe, nem que a aplicacao la dentro pareca doente. Reiniciar o
# `otrs_executor` com Selenium em voo deixa chamado pela metade no OTRS, que e
# o pior estrago possivel neste sistema -- o proprio `scripts/deploy.sh` se
# recusa a reiniciar o executor com a fila ocupada, pelo mesmo motivo.
# Container de pe porem doente e trabalho do Uptime Kuma, que le o `/api/saude`
# e sabe o motivo; um watchdog agindo ai estaria chutando no escuro.

set -u

# O Evolution GO entra aqui junto com os quatro do OTRS, e o postgres vem
# ANTES dele de proposito (o app precisa do banco). Nao e enfeite: a mesma
# queda de energia de 16/08 derrubou os dois, e como ninguem os vigiava eles
# passaram 27h fora. As 06:02 de 17/08 o executor criou certinho o chamado
# 2026081762000291 (Patos de Minas) e o aviso por WhatsApp NAO saiu -- os dois
# supervisores ficaram sem saber de uma troca de poste. "Chamado criado sem
# avisar ninguem" e uma das seis causas de 503 em core/saude.py justamente
# porque esse silencio custa caro; vigiar o OTRS e nao vigiar o canal de aviso
# deixava a corrente inteira valendo pelo elo mais fraco.
#
# O `uptime-kuma` vem PRIMEIRO, e pelo mesmo raciocinio levado ao limite. Ele
# nao faz parte do sistema: ele e quem CONTA que o sistema caiu -- foi o alerta
# dele, as 6:41, que revelou a queda de 16/08. Fora da lista, uma segunda queda
# de energia poderia deixa-lo para tras exatamente como deixou os quatro do
# OTRS, e ai o silencio nao seria "nada quebrou", seria "ninguem mais avisa".
# E a unica falha deste box que se esconde sozinha.
#
# Primeiro na ordem porque o laco inicia um por vez e o `docker start` bloqueia:
# subindo o monitor antes dos monitorados, a propria recuperacao fica visivel
# no Kuma em vez de acontecer as cegas.
#
# O QUE ESTA LISTA NAO TEM, E POR QUE
# Ate 11/10/2026 ela incluia `otrs_api otrs_web otrs_executor otrs_backup`.
# Depois do corte para a VPS esses quatro estao parados no ZimaOS DE PROPOSITO:
# sao o rollback, com o banco intacto. Um watchdog que os iniciasse poria um
# SEGUNDO executor no ar, com um `historico.db` que nao enxerga o da VPS. A
# `reivindicar_agendamento()` e a trava de automacao protegem dentro de UM
# host, entao duas instancias vivas significam chamado DUPLICADO numa fila que
# equipe de campo atende -- e chamado duplicado nao tem desfazer.
#
# Isso nao era hipotese, era gatilho a mao: o container `otrs-watchdog` ficou
# parado junto com os quatro no corte, e "religar o watchdog" e exatamente o
# conserto que alguem tentaria para a Evolution voltar a ser vigiada. Teria
# aberto chamado duplicado pela porta da frente.
#
# Sobra o que e LOCAL deste box e nunca foi parado de proposito: o canal de
# aviso (Evolution + banco dela), o monitor e o puxador de backup da VPS.
#
# SE O ROLLBACK ACONTECER, os quatro voltam para ca na MESMA mudanca em que o
# ZimaOS voltar a ser producao -- e o executor da VPS tem que parar antes.
# A Evolution saiu daqui em 11/10/2026: o canal de aviso mudou para a VPS
# (Fase 5 de `docs/migracao-vps.md`). Mante-la na lista fez o watchdog
# RELIGAR, 60s depois, a instancia velha que o corte acabara de parar --
# registrado no log as 23:19:12. Foi inofensivo so porque o
# `CONNECT_ON_STARTUP: "false"` do compose dela impede que subir o
# container seja o mesmo que conectar; sem isso, duas instancias com o
# mesmo jid teriam derrubado a que acabara de virar producao.
#
# Quem vigia a Evolution agora e o proprio OTRS: "chamado criado sem
# avisar ninguem" e uma das causas de 503 em `core/saude.py`, e ela mede
# o que importa (o aviso saiu?) em vez de uma porta aberta.
ALVOS="uptime-kuma otrs_backup_vps"
INTERVALO=60
# O dockerd levou 5 minutos para assentar depois da queda de energia. Sem esta
# carencia o primeiro `docker start` cairia justamente no laco de limpeza de
# endpoints e falharia - o laco se recuperaria depois, mas o log ficaria cheio
# de falha que nao e falha.
CARENCIA=120
LOG=/watchdog/watchdog.log
LOG_MAX=1048576   # 1 MB; o /DATA deste box ja esta em 84%

registrar() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"
    if [ "$(wc -c < "$LOG" 2>/dev/null || echo 0)" -gt "$LOG_MAX" ]; then
        tail -n 500 "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG"
    fi
}

esta_de_pe() {
    [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]
}

registrar "[watchdog] subindo; carencia de ${CARENCIA}s para o dockerd assentar"
sleep "$CARENCIA"
registrar "[watchdog] vigiando: $ALVOS (a cada ${INTERVALO}s)"

while true; do
    for c in $ALVOS; do
        # Container que nem existe esta fora do alcance de `docker start`:
        # recriar exige o compose, e faze-lo daqui seria adivinhar a receita.
        # Registra alto e segue - e caso para humano.
        if ! docker inspect "$c" >/dev/null 2>&1; then
            registrar "[watchdog] $c NAO EXISTE - precisa de 'docker compose up -d' (nao e coisa que eu recrie)"
            continue
        fi

        esta_de_pe "$c" && continue

        estado="$(docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}}' "$c" 2>/dev/null)"
        registrar "[watchdog] $c parado ($estado) - iniciando"
        if docker start "$c" >/dev/null 2>&1; then
            registrar "[watchdog] $c iniciado com sucesso"
        else
            # Nao insiste em rajada: a proxima volta do laco tenta de novo em
            # INTERVALO segundos. Falha continua vira linha repetida no log,
            # que e o sinal de que o problema nao e "container caiu".
            registrar "[watchdog] $c FALHOU ao iniciar - nova tentativa em ${INTERVALO}s"
        fi
    done
    sleep "$INTERVALO"
done
