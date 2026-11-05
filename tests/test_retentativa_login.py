# -*- coding: utf-8 -*-
"""Falha transitória de login volta à fila com espera; as outras viram erro.

Em 04/11/2026 o certificado do OTRS venceu e foi renovado em menos de uma hora,
mas o #208 tinha falhado e só voltou porque um humano o reabriu — "a tempo" por
sorte. Senha recusada, ao contrário, nunca se repete: martelaria a conta.
"""
import pytest


@pytest.fixture
def falhar(core, executor_mod, robo, monkeypatch):
    """Faz o robô falhar no login com o `tipo` pedido."""
    def _falhar(tipo, motivo="Certificado TLS do OTRS inválido (X)."):
        class RoboQueFalha(robo):
            def executar(self, dados, conferir_duplicata=False):
                robo.conferiu_duplicata = conferir_duplicata
                self.tipo_falha, self.motivo_falha = tipo, motivo
                return False, None, None
        monkeypatch.setattr(executor_mod, "OTRSRobot", RoboQueFalha)
    return _falhar


def _executar(core, ag_id):
    core.executar_agendamento(None, core.obter_agendamento(ag_id))
    return core.obter_agendamento(ag_id)


@pytest.mark.parametrize("tipo", ["certificado", "indisponivel", "sessao"])
def test_falha_transitoria_volta_para_a_fila(core, agendar, falhar, tipo):
    falhar(tipo)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    ag = _executar(core, ag_id)

    assert ag["status"] == core.AG_PENDENTE
    assert ag["tentativas"] == 1
    assert "Nova tentativa em 10 min" in ag["ultimo_erro"]
    assert "Certificado TLS" in ag["ultimo_erro"], "o motivo continua visível na tela"


def test_a_nova_tentativa_fica_no_futuro(core, agendar, falhar):
    falhar("certificado")
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    ag = _executar(core, ag_id)

    from datetime import datetime
    quando = datetime.fromisoformat(ag["executar_em"])
    espera = (quando - core.agora_br()).total_seconds() / 60
    assert 9 <= espera <= 10.1, espera
    assert core.agendamentos_a_executar()[0] == [], "ainda não venceu: o executor não pega"


def test_a_espera_cresce_e_depois_vira_erro(core, agendar, falhar, executor_mod):
    """10 → 20 → 40 min e, esgotadas as retentativas, `AG_ERRO` com alerta."""
    falhar("certificado")
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    esperas = []
    for _ in range(3):
        ag = _executar(core, ag_id)
        from datetime import datetime
        esperas.append(round((datetime.fromisoformat(ag["executar_em"])
                              - core.agora_br()).total_seconds() / 60))
        assert ag["status"] == core.AG_PENDENTE

    assert esperas == [10, 20, 40]
    ag = _executar(core, ag_id)
    assert ag["status"] == core.AG_ERRO, "esgotou: vira erro, com 503 e WhatsApp"
    assert ag["tentativas"] == 4


@pytest.mark.parametrize("tipo", ["credencial", "inesperada", None])
def test_senha_recusada_e_tela_inesperada_nao_se_repetem(core, agendar, falhar, tipo):
    """Repetir login recusado é o caminho para o Znuny bloquear a conta."""
    falhar(tipo)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    ag = _executar(core, ag_id)

    assert ag["status"] == core.AG_ERRO
    assert ag["tentativas"] == 1


def test_a_retentativa_passa_pelo_guarda_de_duplicata(core, agendar, falhar, robo):
    """`tentativas > 0` liga o guarda — e é ele que protege se algo escapar."""
    falhar("certificado")
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)
    _executar(core, ag_id)
    assert robo.conferiu_duplicata is False, "a primeira vez não paga o guarda"

    _executar(core, ag_id)

    assert robo.conferiu_duplicata is True


def test_se_nao_conseguir_reabrir_fica_em_erro(core, agendar, falhar, executor_mod, monkeypatch):
    """Lado seguro: `AG_ERRO` alarma; um agendamento perdido, não."""
    falhar("certificado")
    monkeypatch.setattr(executor_mod, "reabrir_agendamento", lambda *a, **k: False)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    ag = _executar(core, ag_id)

    assert ag["status"] == core.AG_ERRO
    assert ag["tentativas"] == 1, "a tentativa conta UMA vez, não duas"
    assert "Certificado TLS" in ag["ultimo_erro"]
    assert "Nova tentativa" not in ag["ultimo_erro"], (
        "a tela não pode prometer uma tentativa que não vai acontecer")
    assert "não consegui reagendar" in (ag["progresso"] or ""), (
        "o progresso também não pode anunciar uma nova tentativa que não existe")


def test_se_a_reabertura_estourar_fica_em_erro_com_o_motivo(core, agendar, falhar,
                                                            executor_mod, monkeypatch):
    falhar("certificado")

    def estoura(*_a, **_k):
        raise RuntimeError("banco travado")

    monkeypatch.setattr(executor_mod, "reabrir_agendamento", estoura)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    ag = _executar(core, ag_id)

    assert ag["status"] == core.AG_ERRO
    assert "Certificado TLS" in ag["ultimo_erro"], (
        "o motivo do robô não pode ser trocado pelo erro interno")
    assert "RuntimeError" not in ag["ultimo_erro"]


def test_falha_depois_de_criar_o_pai_nunca_e_repetida(core, agendar, robo, executor_mod, monkeypatch):
    """O login vem antes de tudo; depois do pai, repetir DUPLICARIA o chamado."""
    class RoboQueFalhaDepoisDoPai(robo):
        def executar(self, dados, conferir_duplicata=False):
            self.tipo_falha = "certificado"      # mesmo com o tipo marcado
            return False, "2026110562000001", None

    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboQueFalhaDepoisDoPai)
    ag_id = agendar(dias_para_executar=-1, dias_ate_a_obra=3)

    ag = _executar(core, ag_id)

    assert ag["status"] == core.AG_ERRO
    assert ag["chamado_pai"] == "2026110562000001"
