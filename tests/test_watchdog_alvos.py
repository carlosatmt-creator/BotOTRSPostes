# -*- coding: utf-8 -*-
"""O `scripts/otrs-watchdog.sh` só inicia container parado — e é isso que o
torna perigoso depois do corte para a VPS.

Ele roda no ZimaOS, onde os quatro containers do OTRS estão parados DE
PROPÓSITO (são o rollback, com o banco intacto). Iniciá-los poria um segundo
executor no ar, com um `historico.db` que não enxerga o da VPS —
`reivindicar_agendamento()` e a trava de automação protegem dentro de UM host.
Duas instâncias vivas significam chamado DUPLICADO numa fila que equipe de
campo atende, e chamado duplicado não tem desfazer.

Como o `deploy.sh`, este script não é executado pelos testes: eles leem a
FONTE, igual ao `tests/test_robo.py` para a ordem das chamadas e ao
`tests/test_deploy_alvos.py` para o perfil de alvo.
"""
import io
import re
from pathlib import Path

import pytest

WATCHDOG = Path(__file__).resolve().parent.parent / "scripts" / "otrs-watchdog.sh"
FONTE = io.open(WATCHDOG, encoding="utf-8").read()

# Os quatro que o cutover parou de propósito no ZimaOS.
DO_OTRS_NO_ZIMAOS = ("otrs_api", "otrs_web", "otrs_executor", "otrs_backup")


def _alvos():
    """A lista que o laço percorre, como lista de nomes."""
    achado = re.search(r'^ALVOS="([^"]*)"', FONTE, re.M)
    assert achado, "não achei a linha ALVOS= no watchdog"
    return achado.group(1).split()


@pytest.mark.parametrize("container", DO_OTRS_NO_ZIMAOS)
def test_o_watchdog_nao_ressuscita_o_otrs_do_zimaos(container):
    """O pior estrago possível deste sistema, por um `docker start`.

    O gatilho é realista e não hipotético: o próprio `otrs-watchdog` ficou
    parado junto com os quatro no corte de 11/10/2026, e "religar o watchdog"
    é exatamente o conserto que alguém tentaria para a Evolution voltar a ser
    vigiada — a Evolution ficou no ZimaOS e está na cadeia de aviso.

    `otrs_backup` precisa de comparação EXATA: `otrs_backup_vps` começa com o
    mesmo texto e é legítimo (é o que puxa a cópia da VPS para o HDD-Storage).
    """
    assert container not in _alvos(), (
        "%s está em ALVOS: o watchdog o iniciaria, e com o da VPS no ar isso é "
        "chamado duplicado" % container
    )


def test_o_monitor_continua_vigiado():
    """O `uptime-kuma` é quem CONTA que algo caiu — a falha que se esconde.

    Ele não faz parte do sistema; se uma queda o deixasse para trás como deixou
    os quatro do OTRS em 16/08, o silêncio deixaria de significar "nada
    quebrou" e passaria a significar "ninguém mais avisa".

    A EVOLUTION SAIU desta lista em 11/10/2026, e não por descuido: o canal de
    aviso mudou para a VPS (Fase 5 de `docs/migracao-vps.md`). Mantê-la aqui
    fez o watchdog RELIGAR, 60s depois, a instância velha que o corte acabara
    de parar — está no log dele às 23:19:12. Foi inofensivo só porque o
    `CONNECT_ON_STARTUP: "false"` impede que subir o container seja o mesmo que
    conectar; sem isso, duas instâncias com o mesmo `jid` teriam derrubado a
    que acabara de virar produção.

    Quem vigia a Evolution agora é o próprio OTRS: "chamado criado sem avisar
    ninguém" é uma das causas de 503 em `core/saude.py`, e ela mede o que
    importa — se o aviso saiu — em vez de uma porta aberta.
    """
    alvos = _alvos()
    assert "uptime-kuma" in alvos, "o monitor saiu de ALVOS"
    assert "otrs_backup_vps" in alvos, (
        "o puxador de backup da VPS saiu de ALVOS: sem ele a cópia fora do "
        "site para de ser feita e nada acusa"
    )
    for mudou_de_casa in ("evolution-go", "evolution-go-postgres"):
        assert mudou_de_casa not in alvos, (
            "%s voltou para ALVOS: o watchdog religaria a instância velha, e "
            "duas com o mesmo jid derrubam a de produção" % mudou_de_casa
        )


def test_o_kuma_vem_antes_dos_que_ele_vigia():
    """O laço inicia um por vez e o `docker start` bloqueia.

    Subindo o monitor antes dos monitorados, a própria recuperação aparece no
    Kuma em vez de acontecer às cegas. É ordem, não enfeite — e é o tipo de
    detalhe que se perde quando alguém reordena a lista para "organizar".
    """
    alvos = _alvos()
    assert alvos[0] == "uptime-kuma", (
        "o uptime-kuma deixou de ser o primeiro: a recuperação ficaria invisível"
    )


def test_o_watchdog_nunca_reinicia_container_de_pe():
    """A regra que não pode cair, e que o diferencia de um supervisor burro.

    Reiniciar o `otrs_executor` com Selenium em voo deixa chamado pela metade
    no OTRS. Por isso o laço só age depois de `esta_de_pe` dar falso, e nunca
    chama `docker restart` — container de pé porém doente é trabalho do Kuma,
    que lê o `/api/saude` e sabe o motivo.
    """
    # O `docker restart otrs-watchdog` do cabeçalho é instrução de INSTALAÇÃO,
    # em comentário — não é o laço agindo. Por isso a checagem é no CÓDIGO.
    codigo = "\n".join(l for l in FONTE.split("\n") if not l.lstrip().startswith("#"))
    assert "docker restart" not in codigo, (
        "há um `docker restart` no CÓDIGO do watchdog; ele só pode INICIAR parado"
    )
    assert "docker start" in codigo, "o watchdog deixou de iniciar container parado"
