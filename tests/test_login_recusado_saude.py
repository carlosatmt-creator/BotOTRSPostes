# -*- coding: utf-8 -*-
"""A falha de login da consulta de status vira alarme, e some quando o login volta.

Em 27/10 (senha trocada) e 04/11/2026 (certificado vencido) a consulta falhou e o
único rastro era uma linha de log: o Histórico seguia dizendo "verificado em…" com
os selos congelados, e o /api/saude respondia 200.
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

MOTIVO = "Certificado TLS do OTRS inválido (ERR_CERT_DATE_INVALID)."


@pytest.fixture
def saudavel(core, backup_recente):
    """Base verde: com executor vivo e backup em dia, só a falha de login pode acender."""
    core.registrar_heartbeat()
    return core


def _recusar(core, quando=None, motivo=MOTIVO):
    from core import saude
    saude.registrar_login_recusado(motivo)
    if quando is not None:
        import json
        with open(saude.STATUS_LOGIN_RECUSADO_FILE, "w", encoding="utf-8") as f:
            json.dump({"em": quando.isoformat(), "motivo": motivo}, f)


def test_sem_falha_de_login_o_sistema_esta_saudavel(saudavel):
    assert saudavel.diagnostico()["ok"] is True


def test_login_recusado_vira_causa_de_503_com_o_motivo(saudavel):
    _recusar(saudavel)

    diag = saudavel.diagnostico()

    assert diag["ok"] is False
    assert any("login no OTRS" in p and "ERR_CERT_DATE_INVALID" in p for p in diag["problemas"]), \
        diag["problemas"]
    assert diag["status_otrs"]["login_motivo"] == MOTIVO


def test_verificacao_mais_nova_que_a_falha_apaga_o_alarme(saudavel):
    """Uma consulta que deu certo DEPOIS prova que o login voltou."""
    _recusar(saudavel, saudavel.agora_br() - timedelta(minutes=30))
    saudavel.salvar_chamado_historico("Troca de postes A", "2026110500001", None)
    saudavel.atualizar_status_no_historico({"2026110500001": "aberto"})

    diag = saudavel.diagnostico()

    assert diag["ok"] is True, diag["problemas"]
    assert diag["status_otrs"]["login_recusado_em"] is None


def test_falha_antiga_demais_se_apaga_sozinha(saudavel):
    """Sem nada a verificar, nenhuma consulta limparia o alarme: a janela o faz."""
    from core import saude
    _recusar(saudavel, saudavel.agora_br() - timedelta(hours=saude.LOGIN_RECUSADO_JANELA_H + 1))

    assert saudavel.diagnostico()["ok"] is True


def test_motivo_ausente_nao_quebra_a_mensagem(saudavel):
    _recusar(saudavel, motivo=None)

    problemas = saudavel.diagnostico()["problemas"]

    assert any("motivo não registrado" in p for p in problemas), problemas


def test_arquivo_corrompido_nao_derruba_o_diagnostico(saudavel):
    from core import saude
    with open(saude.STATUS_LOGIN_RECUSADO_FILE, "w", encoding="utf-8") as f:
        f.write("{lixo")

    assert saudavel.diagnostico()["ok"] is True


def test_a_rota_de_status_expoe_a_falha(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    cliente = TestClient(api.app)
    cliente.headers.update({"X-API-Key": "token-de-teste"})
    assert cliente.get("/status").json()["login_recusado_em"] is None

    _recusar(core)
    corpo = cliente.get("/status").json()

    assert corpo["login_recusado_em"] is not None
    assert corpo["login_motivo"] == MOTIVO


# --- o executor -------------------------------------------------------------

def test_o_executor_grava_o_motivo_junto_da_recusa(core, executor_mod):
    from core import saude

    class RoboQueRecusa:
        login_recusado = True
        motivo_falha = MOTIVO
        ticket_ids_lidos = {}

        def __init__(self, config, status_callback=None):
            pass

        def consultar_status_chamados(self, numeros, **_k):
            return {}

    core.salvar_chamado_historico("Troca de postes A", "2026110500001", None)
    executor_mod.OTRSRobot = RoboQueRecusa
    executor_mod._ciclo_status(config=None, forcado=True)

    assert saude.ler_login_recusado()["motivo"] == MOTIVO


def test_chamado_criado_com_sucesso_limpa_o_alarme(core, saudavel, agendar, robo):
    """A senha foi corrigida e um chamado saiu: o alarme não pode esperar horas
    pela próxima consulta de status."""
    _recusar(core)
    assert saudavel.diagnostico()["ok"] is False
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert saudavel.diagnostico()["ok"] is True


def test_chamado_que_falha_nao_limpa_o_alarme(core, saudavel, agendar, robo):
    _recusar(core)
    robo.desfecho = (False, None, None)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    core.executar_agendamento(None, core.obter_agendamento(ag_id))

    assert any("login no OTRS" in p for p in saudavel.diagnostico()["problemas"])


def test_consulta_que_leu_estados_limpa_a_recusa(core, executor_mod, robo_consulta_ok=None):
    from core import saude

    class RoboQueLe:
        login_recusado = False
        motivo_falha = None
        ticket_ids_lidos = {}

        def __init__(self, config, status_callback=None):
            pass

        def consultar_status_chamados(self, numeros, **_k):
            return {n: "aberto" for n in numeros}

    core.salvar_chamado_historico("Troca de postes A", "2026110500001", None)
    _recusar(core)
    executor_mod.OTRSRobot = RoboQueLe
    executor_mod._ciclo_status(config=None, forcado=True)

    assert saude.ler_login_recusado() is None


def test_ler_arquivo_corrompido_ou_sem_data_devolve_none(core):
    """Direto na função: `diagnostico()` tem o próprio cercado e esconderia a falha dela."""
    import json
    from core import saude
    for conteudo in ("{lixo", json.dumps({"sem": "data"}), json.dumps({"em": "ontem"}),
                     json.dumps({"em": None}), "[]"):
        with open(saude.STATUS_LOGIN_RECUSADO_FILE, "w", encoding="utf-8") as f:
            f.write(conteudo)
        assert saude.ler_login_recusado() is None, conteudo
