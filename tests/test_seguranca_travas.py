# -*- coding: utf-8 -*-
"""Bloqueio do painel por tentativas e a trava de automação."""
import os
import time
from datetime import timedelta

import core.seguranca as seg


def test_bloqueio_vencido_devolve_as_cinco_tentativas(core, monkeypatch):
    """O contador ficava em 5 depois dos 15 minutos: UM erro de digitação
    trancava o painel de novo por mais 15."""
    agora = core.agora_br()
    monkeypatch.setattr(seg, "agora_br", lambda: agora)
    for _ in range(seg.LOCKOUT_MAX_TENTATIVAS):
        seg._registrar_tentativa_falha_painel()
    assert seg._painel_esta_bloqueado()[0]

    depois = agora + timedelta(minutes=seg.LOCKOUT_DURACAO_MINUTOS + 1)
    monkeypatch.setattr(seg, "agora_br", lambda: depois)
    seg._registrar_tentativa_falha_painel()

    assert not seg._painel_esta_bloqueado()[0], "um erro depois do bloqueio trancou de novo"


def test_trava_recem_criada_e_vazia_nao_e_tomada(core):
    """O `O_EXCL` cria o arquivo e SÓ DEPOIS escreve o JSON. Quem lesse nesse
    intervalo chamava de corrompida, apagava e adquiria também: dois donos."""
    with open(seg.AUTOMACAO_LOCK_FILE, "w"):
        pass

    obtida, _ = seg.adquirir_lock_automacao(quem="segundo")

    assert not obtida
    assert os.path.exists(seg.AUTOMACAO_LOCK_FILE)


def test_trava_corrompida_de_verdade_ainda_e_liberada(core):
    """O outro lado: lixo antigo não pode travar o sistema para sempre."""
    with open(seg.AUTOMACAO_LOCK_FILE, "w") as f:
        f.write("{lixo")
    velho = time.time() - 60
    os.utime(seg.AUTOMACAO_LOCK_FILE, (velho, velho))

    obtida, _ = seg.adquirir_lock_automacao(quem="depois do crash")

    assert obtida
