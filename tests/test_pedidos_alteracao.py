"""Pedidos de alteração (v1.65.0): usuário comum remarca e cancela por PEDIDO.

O que importa aqui são as decisões de 10/11/2026: o pedido não muda nada até
um admin aprovar, enquanto espera VALE O ORIGINAL (o executor não espera
ninguém), e aprovar passa pelas mesmas barreiras que o admin tem direto — nada
alcança um agendamento `executando`.
"""
from datetime import timedelta

import pytest

import core.pedidos_alteracao as pa

fastapi_testclient = pytest.importorskip("fastapi.testclient")


def _ag(agendar):
    return agendar(dias_para_executar=2, dias_ate_a_obra=5)


def _status(core, ag_id):
    return core.obter_agendamento(ag_id)["status"]


# ------------------------------------------------------------------ núcleo
def test_pedido_nao_muda_o_agendamento(core, agendar):
    ag_id = _ag(agendar)
    antes = core.obter_agendamento(ag_id)
    pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "joao", core.agora_br() + timedelta(days=4))
    depois = core.obter_agendamento(ag_id)
    assert (depois["executar_em"], depois["status"]) == (antes["executar_em"], antes["status"])
    (p,) = pa.listar_pedidos()["pendentes"]
    assert (p["ag_id"], p["tipo"], p["pedido_por"]) == (ag_id, "remarcar", "joao")


def test_um_pedido_pendente_por_agendamento(core, agendar):
    ag_id = _ag(agendar)
    pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")
    with pytest.raises(pa.AlteracaoRecusada, match="Já há um pedido"):
        pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "maria", core.agora_br() + timedelta(days=4))


def test_aprovar_remarcacao_aplica_a_data_pedida(core, agendar):
    ag_id = _ag(agendar)
    nova = (core.agora_br() + timedelta(days=4)).replace(microsecond=0)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "joao", nova)
    assert pa.aprovar(pid, "chefe") == pa.PA_APROVADO
    assert core.obter_agendamento(ag_id)["executar_em"] == pa._banco._iso_br(nova)
    (r,) = pa.listar_pedidos()["recentes"]
    assert (r["status"], r["decidido_por"]) == ("aprovado", "chefe")


def test_aprovar_cancelamento_cancela(core, agendar):
    ag_id = _ag(agendar)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")
    pa.aprovar(pid, "chefe")
    assert _status(core, ag_id) == "cancelado"


def test_recusar_deixa_o_agendamento_como_estava(core, agendar):
    ag_id = _ag(agendar)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")
    pa.recusar(pid, "chefe", "a obra está confirmada")
    assert _status(core, ag_id) == "pendente"
    (r,) = pa.listar_pedidos()["recentes"]
    assert (r["status"], r["motivo"]) == ("recusado", "a obra está confirmada")


def test_decidir_duas_vezes_nao_vale(core, agendar):
    ag_id = _ag(agendar)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")
    pa.recusar(pid, "chefe")
    with pytest.raises(pa.AlteracaoRecusada, match="já foi decidido"):
        pa.aprovar(pid, "outro-admin")
    assert _status(core, ag_id) == "pendente"


def test_vale_o_original_se_o_executor_pegar_antes(core, agendar):
    """Decisão de 10/11/2026: o pedido não segura o executor. Se ele reivindicou
    o agendamento, aprovar não pode devolvê-lo para `pendente` — seria o
    chamado duplicado que `AG_STATUS_EDITAVEIS` existe para impedir."""
    ag_id = _ag(agendar)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "joao",
                             core.agora_br() + timedelta(days=4))
    assert core.reivindicar_agendamento(ag_id)          # o executor pegou

    assert pa.aprovar(pid, "chefe") == pa.PA_SEM_EFEITO
    assert _status(core, ag_id) == "executando", "execução em voo não se desfaz"


def test_pedido_que_perdeu_o_objeto_sai_da_fila_do_admin(core, agendar):
    """Executou antes da decisão: o admin não deve ver um pedido que não tem
    mais sobre o que agir."""
    ag_id = _ag(agendar)
    pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")
    core.reivindicar_agendamento(ag_id)
    core._finalizar_agendamento(ag_id, core.AG_EXECUTADO, "111", "222")

    v = pa.listar_pedidos()
    assert v["pendentes"] == []
    assert v["recentes"][0]["status"] == "sem_efeito"


def test_data_pedida_que_ja_passou_nao_e_aprovada(core, agendar, monkeypatch):
    ag_id = _ag(agendar)
    nova = core.agora_br() + timedelta(hours=1)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "joao", nova)
    original = core.obter_agendamento(ag_id)["executar_em"]
    monkeypatch.setattr(pa, "agora_br", lambda: nova + timedelta(minutes=5))

    with pytest.raises(pa.AlteracaoRecusada, match="já passou"):
        pa.aprovar(pid, "chefe")
    assert core.obter_agendamento(ag_id)["executar_em"] == original
    assert pa.listar_pedidos()["pendentes"][0]["id"] == pid, "fica para o admin recusar"


def test_pedido_com_data_no_passado_e_recusado_na_hora(core, agendar):
    ag_id = _ag(agendar)
    with pytest.raises(pa.AlteracaoRecusada, match="futuro"):
        pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "joao", core.agora_br() - timedelta(hours=1))


def test_agendamento_com_erro_pode_pedir_cancelamento_mas_nao_remarcacao(core, agendar):
    """Mesmas regras do admin: erro se cancela (AG_STATUS_CANCELAVEIS), mas
    não se remarca — para isso existe o "Reagendar", que é livre."""
    ag_id = _ag(agendar)
    core.reivindicar_agendamento(ag_id)
    core._finalizar_agendamento(ag_id, core.AG_ERRO, None, None, erro="cidade")
    with pytest.raises(pa.AlteracaoRecusada, match="não pode mais ser remarcado"):
        pa.pedir_alteracao(ag_id, pa.TIPO_REMARCAR, "joao", core.agora_br() + timedelta(days=1))
    pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")


# ------------------------------------------------------------------ API
@pytest.fixture
def cliente(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste", "X-Usuario-Sessao": "joao"})
    return c


OPERADOR = {"X-Usuario-Papel": "operador"}
ADMIN = {"X-Usuario-Papel": "admin", "X-Usuario-Sessao": "chefe"}


def test_operador_nao_remarca_nem_cancela_direto(cliente, core, agendar):
    ag_id = _ag(agendar)
    futuro = (core.agora_br() + timedelta(days=4)).isoformat()
    assert cliente.put(f"/agendamentos/{ag_id}", json={"executar_em": futuro},
                       headers=OPERADOR).status_code == 403
    assert cliente.delete(f"/agendamentos/{ag_id}", headers=OPERADOR).status_code == 403
    assert _status(core, ag_id) == "pendente"
    # Admin e cliente de máquina (sem papel) seguem agindo direto.
    assert cliente.put(f"/agendamentos/{ag_id}", json={"executar_em": futuro},
                       headers=ADMIN).status_code == 200
    assert cliente.delete(f"/agendamentos/{ag_id}").status_code == 200


def test_fluxo_pedido_e_aprovacao_pela_api(cliente, core, agendar):
    ag_id = _ag(agendar)
    r = cliente.post(f"/agendamentos/{ag_id}/pedidos", json={"tipo": "cancelar"},
                     headers=OPERADOR)
    assert r.status_code == 202, r.text
    pid = r.json()["id"]
    assert _status(core, ag_id) == "pendente"

    assert cliente.post(f"/pedidos-de-alteracao/{pid}/aprovar",
                        headers=OPERADOR).status_code == 403
    r = cliente.post(f"/pedidos-de-alteracao/{pid}/aprovar", headers=ADMIN)
    assert (r.status_code, r.json()["status"]) == (200, "aprovado")
    assert _status(core, ag_id) == "cancelado"
    assert cliente.get("/pedidos-de-alteracao").json()["recentes"][0]["decidido_por"] == "chefe"


def test_recusa_pela_api_com_motivo(cliente, core, agendar):
    ag_id = _ag(agendar)
    pid = cliente.post(f"/agendamentos/{ag_id}/pedidos", json={"tipo": "cancelar"},
                       headers=OPERADOR).json()["id"]
    assert cliente.post(f"/pedidos-de-alteracao/{pid}/recusar", json={"motivo": "não"},
                        headers=OPERADOR).status_code == 403
    assert cliente.post(f"/pedidos-de-alteracao/{pid}/recusar", json={"motivo": "não"},
                        headers=ADMIN).status_code == 200
    assert _status(core, ag_id) == "pendente"


def test_pedido_invalido_vira_erro_legivel(cliente, core, agendar):
    ag_id = _ag(agendar)
    assert cliente.post("/agendamentos/9999/pedidos", json={"tipo": "cancelar"}
                        ).status_code == 404
    assert cliente.post(f"/agendamentos/{ag_id}/pedidos", json={"tipo": "apagar"}
                        ).status_code == 422
    assert cliente.post(f"/agendamentos/{ag_id}/pedidos",
                        json={"tipo": "remarcar"}).status_code == 422, "sem data"
    assert cliente.post(f"/agendamentos/{ag_id}/pedidos",
                        json={"tipo": "cancelar", "extra": 1}).status_code == 422
    cliente.post(f"/agendamentos/{ag_id}/pedidos", json={"tipo": "cancelar"})
    assert cliente.post(f"/agendamentos/{ag_id}/pedidos", json={"tipo": "cancelar"}
                        ).status_code == 409


def test_pedido_exige_token(cliente, core, agendar):
    ag_id = _ag(agendar)
    sem = {"X-API-Key": "errado"}
    assert cliente.post(f"/agendamentos/{ag_id}/pedidos", json={"tipo": "cancelar"},
                        headers=sem).status_code == 401
    assert cliente.post("/pedidos-de-alteracao/1/aprovar", headers=sem).status_code == 401
    assert cliente.post("/pedidos-de-alteracao/1/recusar", headers=sem).status_code == 401


@pytest.mark.parametrize("tipo", ["notificacao", "mutirao"])
def test_operador_so_abre_troca_de_postes(cliente, core, tipo):
    obra = (core.agora_br() + timedelta(days=6)).date()
    corpo = {"empresa": "OnNet", "cidade": "Patos de Minas", "data_obra": obra.isoformat(),
             "assunto": f"Notificação {obra.strftime('%d/%m/%Y')} - Patos de Minas",
             "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
             "horario": "08:00 às 17:00", "tipo_servico": tipo}
    assert cliente.post("/agendamentos", json=corpo, headers=OPERADOR).status_code == 403
    assert cliente.post("/execucoes", json=corpo, headers=OPERADOR).status_code == 403
    # O mesmo corpo passa para o admin: o 403 acima é do PAPEL, não do corpo.
    assert cliente.post("/agendamentos", json=corpo, headers=ADMIN).status_code == 201


def test_so_uma_decisao_vence_a_corrida(core, agendar):
    """Dois admins clicando ao mesmo tempo: os dois passam por
    `_carregar_pendente` (o pedido ainda está pendente para ambos), e quem
    decide é o UPDATE condicional. O segundo não pode sobrescrever o primeiro."""
    ag_id = _ag(agendar)
    pid = pa.pedir_alteracao(ag_id, pa.TIPO_CANCELAR, "joao")
    assert pa._encerrar(pid, pa.PA_APROVADO, "chefe") is True
    assert pa._encerrar(pid, pa.PA_RECUSADO, "outro") is False
    assert pa.listar_pedidos()["recentes"][0]["decidido_por"] == "chefe"
