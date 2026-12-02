"""Pausa da automação (v1.66.0): nenhum login no OTRS enquanto pausada.

Pedido de 16/11/2026: o acesso ao OTRS acabou (login recusado desde 13/11) e
as tentativas tinham de parar. O que se prova aqui é o que importa de verdade:
pausado, o executor não chama NENHUM dos três ciclos que abrem navegador, mas
continua dando sinal de vida — senão o `/saude` viraria alarme falso.
"""
from datetime import timedelta

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")


class PararDepoisDeUmaVolta:
    """Faz `_loop_executor` dar exatamente uma volta."""

    def __init__(self):
        self.fim = False

    def is_set(self):
        return self.fim

    def wait(self, _s):
        self.fim = True


@pytest.fixture
def ciclos(executor_mod, monkeypatch):
    chamados = []
    # Aceita `destinos` (v1.67.0) e REGISTRA com qual foi chamado. Um dublê
    # que não aceitasse o argumento estouraria TypeError, o laço engoliria, e
    # o teste da pausa passaria sem testar nada — foi o que aconteceu.
    monkeypatch.setattr(executor_mod, "_ciclo_executor",
                        lambda config, destinos=None: chamados.append(
                            "criar" if destinos is None else
                            "criar:" + ",".join(sorted(destinos))) or (0, 0))
    monkeypatch.setattr(executor_mod, "_ciclo_fechamento",
                        lambda config: chamados.append("fechar"))
    monkeypatch.setattr(executor_mod, "_ciclo_status",
                        lambda config, forcado=False: chamados.append("status"))
    for nome in ("alertar_se_preciso", "alertar_execucoes_que_falharam",
                 "alertar_chamados_sem_aviso"):
        monkeypatch.setattr(executor_mod, nome, lambda config: None)
    return chamados


def test_le_o_interruptor_do_env(core, monkeypatch):
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "True")
    assert core.automacao_pausada() is True
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "False")
    assert core.automacao_pausada() is False


def test_pausado_o_executor_nao_abre_navegador_mas_da_sinal(core, executor_mod, ciclos,
                                                            monkeypatch):
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "True")
    executor_mod._loop_executor(core.ConfigManager(), parar=PararDepoisDeUmaVolta())
    # A pausa é do OTRS: só o FlowISP (API, sem navegador) segue criando; nem
    # fechamento nem consulta de status, que são do OTRS.
    assert ciclos == ["criar:flowisp"], "pausado, só o FlowISP pode criar"
    assert core.diagnostico()["executor"]["ultimo_sinal"] is not None, \
        "sem o sinal de vida o /saude acusaria executor morto"


def test_despausado_volta_a_trabalhar(core, executor_mod, ciclos, monkeypatch):
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "False")
    executor_mod._loop_executor(core.ConfigManager(), parar=PararDepoisDeUmaVolta())
    assert ciclos == ["criar", "fechar", "status"]


def test_pausado_a_saude_nao_acusa_fila_nem_login(core, agendar, monkeypatch):
    """Fila parada e login recusado são o que se pediu; acusá-los manteria o
    Telegram tocando por uma situação decidida."""
    import core.saude as saude
    agendar(dias_para_executar=-1, dias_ate_a_obra=3)          # vencido, na fila
    saude.registrar_login_recusado("Login recusado pelo OTRS")

    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "False")
    antes = core.diagnostico()["problemas"]
    assert any("fila" in p for p in antes) and any("login no OTRS" in p for p in antes)

    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "True")
    d = core.diagnostico()
    assert d["pausado"] is True
    assert not any("fila" in p or "login no OTRS" in p for p in d["problemas"])


@pytest.fixture
def cliente(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste"})
    return c


def test_pausado_a_api_recusa_trabalho_para_o_robo(cliente, core, agendar, monkeypatch):
    ag_id = agendar(dias_para_executar=2, dias_ate_a_obra=5)
    obra = (core.agora_br() + timedelta(days=6)).date()
    corpo = {"empresa": "OnNet", "cidade": "Patos de Minas", "data_obra": obra.isoformat(),
             "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
             "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
             "horario": "08:00 às 17:00"}
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "True")
    for metodo, rota, json in [
        ("post", "/execucoes", corpo), ("post", "/agendamentos", corpo),
        ("post", f"/agendamentos/{ag_id}/executar", None),
        ("post", f"/agendamentos/{ag_id}/reabrir", {}),     # o front manda {}
        ("post", "/status/atualizar", None),
        ("post", "/fechamentos", {"chamado_pai": "1", "modo": "automatico"}),
        ("post", "/fechamentos/respostas", None),
        ("post", "/fechamentos/1/respostas", None),
    ]:
        r = (getattr(cliente, metodo)(rota, json=json) if json is not None
             else getattr(cliente, metodo)(rota))
        assert r.status_code == 409, rota
        assert "pausada" in r.json()["detail"], rota
    # O que não toca no OTRS segue livre: cancelar o que ficou na fila.
    assert cliente.delete(f"/agendamentos/{ag_id}").status_code == 200

    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "False")
    assert cliente.post("/execucoes", json=corpo).status_code == 202
