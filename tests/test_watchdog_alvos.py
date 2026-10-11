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


def test_o_canal_de_aviso_continua_vigiado():
    """Tirar demais é o erro simétrico, e custou 27h em agosto.

    Com a Evolution sem vigia, às 06:02 de 17/08 o executor criou o chamado
    2026081762000291 (Patos de Minas) e o WhatsApp não saiu: dois supervisores
    não souberam de uma troca de poste. A Evolution ficou no ZimaOS depois do
    corte, então esta é a razão principal de o watchdog seguir existindo.

    O `uptime-kuma` entra pelo mesmo raciocínio levado ao limite: é quem CONTA
    que algo caiu, e é a única falha deste box que se esconde sozinha.
    """
    alvos = _alvos()
    for obrigatorio in ("evolution-go", "evolution-go-postgres", "uptime-kuma"):
        assert obrigatorio in alvos, "%s saiu de ALVOS" % obrigatorio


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
