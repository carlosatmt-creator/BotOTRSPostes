"""Executor rodando como processo próprio (`executor_main.py`).

O que importa aqui é o que difere do executor-thread: laço em primeiro plano,
encerramento com ordem pelo Event, e a recuperação de execuções interrompidas
acontecendo na subida.
"""
import threading
import time

import pytest


@pytest.fixture
def executor_mod_isolado(core):
    from core import executor
    return executor


def test_rodar_executor_destrava_interrompidos_na_subida(core, executor_mod, agendar, robo):
    """Processo anterior morto deixa registro preso em 'executando'.

    Como só existe um executor, se há algo nesse estado na subida é porque o
    processo morreu no meio — não há execução real em curso.
    """
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    core.reivindicar_agendamento(ag_id)
    assert core.obter_agendamento(ag_id)["status"] == core.AG_EXECUTANDO

    parar = threading.Event()
    parar.set()                       # encerra logo após o primeiro ciclo
    core.rodar_executor(None, parar=parar)

    assert core.obter_agendamento(ag_id)["status"] == core.AG_PENDENTE, \
        "a subida tem que destravar o que ficou preso"


def test_laco_encerra_quando_o_event_e_acionado(core, executor_mod, agendar, robo):
    """SIGTERM no restart do container aciona o Event; o laço tem que sair.

    Sem isso o processo só morreria no SIGKILL, no meio de uma execução.
    """
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    parar = threading.Event()

    t = threading.Thread(target=core.rodar_executor, args=(None,), kwargs={"parar": parar})
    t.start()
    time.sleep(0.5)                   # deixa o primeiro ciclo acontecer
    parar.set()
    t.join(timeout=5)

    assert not t.is_alive(), "o laço não encerrou depois do sinal"
    assert len(robo.chamadas) == 1, "o ciclo que já estava rodando deve concluir"


def test_erro_no_ciclo_nao_derruba_o_laco(core, executor_mod, monkeypatch):
    """Se o laço morresse, os agendamentos parariam de disparar em silêncio."""
    chamadas = {"n": 0}

    def ciclo_que_explode(config):
        chamadas["n"] += 1
        raise RuntimeError("falha simulada no ciclo")

    monkeypatch.setattr(executor_mod, "_ciclo_executor", ciclo_que_explode)
    monkeypatch.setattr(executor_mod, "EXECUTOR_INTERVALO_S", 0.05)

    parar = threading.Event()
    t = threading.Thread(target=core.rodar_executor, args=(None,), kwargs={"parar": parar})
    t.start()
    time.sleep(0.4)
    parar.set()
    t.join(timeout=5)

    assert not t.is_alive()
    assert chamadas["n"] > 1, "o laço tem que continuar depois do erro"


def test_ponto_de_entrada_nao_importa_streamlit():
    """`executor_main` existe justamente para rodar sem interface."""
    import ast
    import os

    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    arvore = ast.parse(open(os.path.join(raiz, "executor_main.py"), encoding="utf-8").read())
    importados = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(a.name.split(".")[0] for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])

    assert "streamlit" not in importados
    assert "core" in importados
