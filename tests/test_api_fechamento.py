"""Rotas da aba Fechamento (v1.63.0): só gravam pedidos, nunca abrem navegador."""
import pytest

from tests.test_fechamento import ASSUNTO, FILHO, PAI, _par

fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture
def cliente(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste", "X-Usuario-Sessao": "carlos"})
    return c


def test_lista_os_candidatos(cliente, core):
    _par(core)
    corpo = cliente.get("/fechamentos").json()
    (c,) = corpo["candidatos"]
    assert (c["chamado_pai"], c["chamado_filho"], c["pode_fechar"]) == (PAI, FILHO, True)
    assert corpo["em_andamento"] is False


def test_previa_traz_o_texto_do_modo_automatico(cliente, core):
    _par(core)
    p = cliente.get(f"/fechamentos/{PAI}/previa").json()
    assert p["assunto"] == "Fechamento " + ASSUNTO
    assert "apos validação do fechamento do chamado filho" in p["texto"]
    assert cliente.get("/fechamentos/999/previa").status_code == 404


def test_escrita_exige_token(cliente, core):
    _par(core)
    sem = {"X-API-Key": "errado"}
    assert cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico"},
                        headers=sem).status_code == 401
    assert cliente.post(f"/fechamentos/{PAI}/respostas", headers=sem).status_code == 401
    assert cliente.delete("/fechamentos/1", headers=sem).status_code == 401


def test_aprovar_automatico_grava_o_pedido_com_o_autor(cliente, core):
    import core.fechamento as fe
    _par(core)
    r = cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico"})
    assert r.status_code == 202, r.text
    (p,) = fe.fechamentos_pendentes()
    assert (p["id"], p["pedido_por"]) == (r.json()["id"], "carlos")

    c = cliente.get("/fechamentos").json()["candidatos"][0]
    assert c["pode_fechar"] is False and c["fechamento"]["status"] == "pendente"
    assert cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico"}
                        ).status_code == 409, "segundo pedido ativo do mesmo pai"


def test_automatico_nao_aceita_texto(cliente, core):
    """Aceitar e ignorar faria a tela achar que mandou um texto que nunca foi usado."""
    _par(core)
    r = cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico",
                                           "texto": "meu texto"})
    assert r.status_code == 422


def test_campo_desconhecido_e_recusado(cliente, core):
    _par(core)
    r = cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "manual",
                                           "assunto": "a", "texto": "b", "causa": "x"})
    assert r.status_code == 422


def test_manual_sem_texto_e_conflito_e_com_texto_passa(cliente, core):
    _par(core)
    assert cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "manual"}
                        ).status_code == 409
    assert cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "manual",
                                              "assunto": "Fechamento X", "texto": "Y"}
                        ).status_code == 202


def test_pai_fora_da_lista_e_conflito(cliente, core):
    _par(core, estado_filho="aberto")
    assert cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico"}
                        ).status_code == 409


def test_cancelar_so_enquanto_pendente(cliente, core):
    import core.fechamento as fe
    _par(core)
    fe_id = cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico"}
                         ).json()["id"]
    assert cliente.delete(f"/fechamentos/{fe_id}").status_code == 200
    novo = cliente.post("/fechamentos", json={"chamado_pai": PAI, "modo": "automatico"}
                        ).json()["id"]
    fe.reivindicar_fechamento(novo)
    assert cliente.delete(f"/fechamentos/{novo}").status_code == 409


def test_pedir_respostas_de_todos(cliente, core):
    import core.fechamento as fe
    assert cliente.post("/fechamentos/respostas").status_code == 409, "sem candidato"
    _par(core)
    assert cliente.post("/fechamentos/respostas",
                        headers={"X-API-Key": "errado"}).status_code == 401
    r = cliente.post("/fechamentos/respostas")
    assert r.status_code == 202, r.text
    assert (r.json()["pedidos"], r.json()["sem_ticket_id"]) == (1, [])
    assert [l["chamado_filho"] for l in fe.leituras_pendentes()] == [FILHO]


def test_pedir_respostas_do_filho(cliente, core):
    import core.fechamento as fe
    _par(core)
    r = cliente.post(f"/fechamentos/{PAI}/respostas")
    assert r.status_code == 202 and r.json()["pedido"] is True
    assert [l["chamado_filho"] for l in fe.leituras_pendentes()] == [FILHO]
