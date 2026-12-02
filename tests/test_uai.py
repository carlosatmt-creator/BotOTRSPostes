"""Uai Telecom no sistema (v1.67.0): destino por empresa e pausa só do OTRS.

O cliente do FlowISP tem os próprios testes (`test_flowisp.py`); aqui se prova a
FIAÇÃO: o agendamento da Uai sai por API, sem robô e sem a trava do OTRS, e os
desfechos viram o status certo — em especial que tarefa já criada nunca vira
erro (reabrir faria a segunda tarefa).
"""
from datetime import timedelta

import pytest

import core.flowisp as fl

fastapi_testclient = pytest.importorskip("fastapi.testclient")

UAI = "Uai Telecom"
DOUGLAS = "u-douglas"


@pytest.fixture
def uai(core, monkeypatch):
    """A Uai cadastrada no mapa de cidades (o mesmo objeto que a validação lê)."""
    import core.cidades as cidades
    monkeypatch.setitem(cidades.CIDADES_POR_EMPRESA, UAI, {"Patos de Minas": "Alto Paranaíba"})


def _dados(core, empresa=UAI, responsaveis=(DOUGLAS,), tipo="troca_postes", dias_obra=5):
    obra = (core.agora_br() + timedelta(days=dias_obra)).strftime("%d/%m/%Y")
    return {"empresa": empresa, "cidade": "Patos de Minas", "regiao": "Alto Paranaíba",
            "assunto": f"Troca de Postes {obra} - Patos de Minas - teste",
            "texto": "detalhes", "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
            "data": obra, "qtd_postes": "2", "horario": "08:00 às 17:00",
            "tipo_servico": tipo, "responsaveis": list(responsaveis)}


def _agendar(core, dados, dias_para_executar=-0.01, arquivos=()):
    quando = core.agora_br() + timedelta(days=dias_para_executar)
    return core.criar_agendamento(quando, dados, list(arquivos), False, dados["data"])


class ClienteFalso:
    """Faz o papel do `ClienteFlowISP` dentro do executor."""
    criadas = []
    resultado = None
    erro = None
    existentes = []

    @classmethod
    def da_config(cls, config, sessao=None):
        return cls()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def tarefas_com_titulo(self, titulo):
        return list(ClienteFalso.existentes)

    def criar_tarefa(self, titulo, descricao, prazo_br, responsaveis, anexos=()):
        ClienteFalso.criadas.append({"titulo": titulo, "descricao": descricao, "prazo": prazo_br,
                                     "responsaveis": responsaveis, "anexos": list(anexos)})
        if ClienteFalso.erro:
            raise ClienteFalso.erro
        return ClienteFalso.resultado or {"id": "tarefa-1", "titulo": titulo, "avisos": []}


class RoboQueNaoPodeNascer:
    def __init__(self, *a, **k):
        raise AssertionError("agendamento da Uai não pode abrir o OTRS")


@pytest.fixture
def flowisp_falso(executor_mod, monkeypatch):
    ClienteFalso.criadas, ClienteFalso.resultado = [], None
    ClienteFalso.erro, ClienteFalso.existentes = None, []
    monkeypatch.setattr(executor_mod, "ClienteFlowISP", ClienteFalso)
    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboQueNaoPodeNascer)
    travas = []
    original = executor_mod.adquirir_lock_automacao
    monkeypatch.setattr(executor_mod, "adquirir_lock_automacao",
                        lambda **kw: travas.append(kw) or original(**kw))
    return travas


# ------------------------------------------------------------------ executor
def test_uai_vai_para_o_flowisp_sem_robo_nem_trava(core, uai, executor_mod, flowisp_falso, tmp_path):
    foto = tmp_path / "poste.jpg"
    foto.write_bytes(b"foto")
    dados = _dados(core)
    ag_id = _agendar(core, dados, arquivos=[str(foto)])

    ok, tarefa, filho = executor_mod.executar_agendamento(core.ConfigManager(),
                                                          core.obter_agendamento(ag_id))
    assert (ok, tarefa, filho) == (True, "tarefa-1", None)
    assert flowisp_falso == [], "a trava é do OTRS; a Uai não a segura"

    (criada,) = ClienteFalso.criadas
    assert criada["titulo"] == dados["assunto"] and criada["prazo"] == dados["data"]
    assert criada["responsaveis"] == [DOUGLAS] and len(criada["anexos"]) == 1
    assert criada["descricao"] == core.montar_corpo_do_chamado(dados), \
        "a descrição é o mesmo corpo que ia para o OTRS"

    ag = core.obter_agendamento(ag_id)
    assert (ag["status"], ag["chamado_pai"], ag["ultimo_erro"]) == ("executado", "tarefa-1", None)
    (reg,) = core.listar_chamados_historico()
    assert (reg["chamado_pai"], reg["destino"], reg["status_pai"]) == ("tarefa-1", "flowisp", "Aberto")
    assert core.numeros_para_verificar() == [], "tarefa do FlowISP não vai para a busca do OTRS"


def test_tarefa_criada_com_aviso_continua_executada(core, uai, executor_mod, flowisp_falso):
    """Responsável ou anexo que falhou NÃO vira erro: reabrir criaria a segunda tarefa."""
    ClienteFalso.resultado = {"id": "tarefa-1", "titulo": "t",
                              "avisos": ["anexo poste.jpg não foi enviado (timeout)"]}
    ag_id = _agendar(core, _dados(core))
    executor_mod.executar_agendamento(core.ConfigManager(), core.obter_agendamento(ag_id))
    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == "executado"
    assert ag["ultimo_erro"].startswith("Tarefa criada, mas: anexo poste.jpg")


def test_talvez_criou_pede_conferencia_antes_de_reabrir(core, uai, executor_mod, flowisp_falso):
    ClienteFalso.erro = fl.TalvezCriou("Sem resposta. Confira no FlowISP antes de reabrir.")
    ag_id = _agendar(core, _dados(core))
    executor_mod.executar_agendamento(core.ConfigManager(), core.obter_agendamento(ag_id))
    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == "erro" and "Confira no FlowISP" in ag["ultimo_erro"]


def test_erro_antes_de_criar_vira_erro_com_o_motivo(core, uai, executor_mod, flowisp_falso):
    ClienteFalso.erro = fl.LoginRecusado("O FlowISP recusou o e-mail ou a senha.")
    ag_id = _agendar(core, _dados(core))
    executor_mod.executar_agendamento(core.ConfigManager(), core.obter_agendamento(ag_id))
    ag = core.obter_agendamento(ag_id)
    assert (ag["status"], ag["ultimo_erro"]) == ("erro", "FlowISP: O FlowISP recusou o e-mail ou a senha.")
    assert core.listar_chamados_historico() == []


def test_retentativa_com_tarefa_de_mesmo_titulo_nao_cria_outra(core, uai, executor_mod, flowisp_falso):
    ClienteFalso.existentes = ["tarefa-antiga"]
    ag_id = _agendar(core, _dados(core))
    with core.banco._conexao_agendamentos() as conn:
        conn.execute("UPDATE agendamentos SET tentativas = 1 WHERE id = ?", (ag_id,))
    executor_mod.executar_agendamento(core.ConfigManager(), core.obter_agendamento(ag_id))
    assert ClienteFalso.criadas == []
    ag = core.obter_agendamento(ag_id)
    assert ag["status"] == "erro" and "tarefa-antiga" in ag["ultimo_erro"]


def test_primeira_vez_nao_consulta_duplicata(core, uai, executor_mod, flowisp_falso):
    """Sem tentativa anterior não há o que duplicar; homônimo legítimo segue."""
    ClienteFalso.existentes = ["tarefa-homonima"]
    ag_id = _agendar(core, _dados(core))
    executor_mod.executar_agendamento(core.ConfigManager(), core.obter_agendamento(ag_id))
    assert len(ClienteFalso.criadas) == 1


def test_onnet_continua_no_otrs(core, executor_mod, monkeypatch, dados_validos):
    usados = []

    class RoboFalso:
        def __init__(self, *a, **k):
            usados.append("otrs")
            self.ticket_ids_lidos = {}

        def executar(self, dados, conferir_duplicata=False):
            return True, "111", "222"

    class FlowISPQueNaoPodeNascer:
        @classmethod
        def da_config(cls, *a, **k):
            raise AssertionError("OnNet não vai para o FlowISP")

    monkeypatch.setattr(executor_mod, "OTRSRobot", RoboFalso)
    monkeypatch.setattr(executor_mod, "ClienteFlowISP", FlowISPQueNaoPodeNascer)
    ag_id = _agendar(core, dict(dados_validos))
    assert executor_mod.executar_agendamento(core.ConfigManager(),
                                             core.obter_agendamento(ag_id))[0] is True
    assert usados == ["otrs"]
    assert core.listar_chamados_historico()[0]["destino"] is None


def test_ciclo_com_destino_so_executa_o_destino_pedido(core, uai, executor_mod, monkeypatch,
                                                      dados_validos):
    """É o que a pausa do OTRS usa: a Uai sai, a OnNet espera intocada."""
    onnet = _agendar(core, dict(dados_validos))
    da_uai = _agendar(core, _dados(core))
    rodados = []
    monkeypatch.setattr(executor_mod, "executar_agendamento",
                        lambda config, ag: rodados.append(ag["id"]) or (True, "x", None))
    executor_mod._ciclo_executor(core.ConfigManager(), destinos={"flowisp"})
    assert rodados == [da_uai]
    assert core.obter_agendamento(onnet)["status"] == "pendente"


# ------------------------------------------------------------------ validação
def test_validacao_da_uai(core, uai):
    assert core.validar_dados(_dados(core)) == []
    assert "Escolha ao menos um responsável no FlowISP." in core.validar_dados(
        _dados(core, responsaveis=()))
    assert "Escolha ao menos um responsável no FlowISP." in core.validar_dados(
        _dados(core, responsaveis=("  ",)))
    assert f"A {UAI} só recebe troca de postes." in core.validar_dados(
        _dados(core, tipo="notificacao"))


def test_onnet_nao_precisa_de_responsavel(core, dados_validos):
    assert core.validar_dados(dict(dados_validos)) == []


def test_destino_por_empresa(core):
    assert core.destino_da_empresa(UAI) == "flowisp"
    assert core.destino_da_empresa(" Uai Telecom ") == "flowisp"
    for empresa in ("OnNet", "Sempre", "", None):
        assert core.destino_da_empresa(empresa) == "otrs"
    assert core.destino_do_agendamento({"dados_json": "{lixo"}) == "otrs"
    assert core.destino_do_agendamento({"dados_json": '{"empresa": "Uai Telecom"}'}) == "flowisp"


# ------------------------------------------------------------------ pausa só do OTRS
def test_pausado_a_saude_ainda_acusa_tarefa_da_uai_atrasada(core, uai, monkeypatch, dados_validos):
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "True")
    _agendar(core, dict(dados_validos), dias_para_executar=-1)
    assert not any("fila" in p for p in core.diagnostico()["problemas"]), \
        "o OTRS parado é o que se pediu"
    _agendar(core, _dados(core), dias_para_executar=-1)
    assert any("fila" in p for p in core.diagnostico()["problemas"]), \
        "a Uai não está pausada: atraso dela é problema"


@pytest.fixture
def cliente(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste"})
    return c


def _corpo_api(core, empresa, **extra):
    obra = (core.agora_br() + timedelta(days=6)).date()
    return {"empresa": empresa, "cidade": "Patos de Minas", "data_obra": obra.isoformat(),
            "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
            "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
            "horario": "08:00 às 17:00", **extra}


def test_pausado_a_api_aceita_a_uai_e_recusa_o_otrs(cliente, core, uai, monkeypatch):
    monkeypatch.setenv("OTRS_AUTOMACAO_PAUSADA", "True")
    r = cliente.post("/execucoes", json=_corpo_api(core, UAI, responsaveis=[DOUGLAS]))
    assert r.status_code == 202, r.text
    assert cliente.post("/execucoes", json=_corpo_api(core, "OnNet")).status_code == 409
    assert cliente.post("/agendamentos", json=_corpo_api(core, "OnNet")).status_code == 409

    # "Criar agora" e "reabrir" olham a empresa do agendamento gravado.
    uai_id = r.json()["id"]
    assert cliente.post(f"/agendamentos/{uai_id}/executar").status_code != 409


def test_api_grava_os_responsaveis(cliente, core, uai):
    r = cliente.post("/agendamentos", json=_corpo_api(core, UAI, responsaveis=[DOUGLAS]))
    assert r.status_code == 201, r.text
    import json
    dados = json.loads(core.obter_agendamento(r.json()["id"])["dados_json"])
    assert dados["responsaveis"] == [DOUGLAS]


def test_api_recusa_uai_sem_responsavel(cliente, core, uai):
    r = cliente.post("/agendamentos", json=_corpo_api(core, UAI))
    assert r.status_code == 422 and "responsável" in r.text


# ------------------------------------------------------------------ fase 2: a tela
def test_destinos_publica_a_regra_do_nucleo(cliente):
    """A tela decide o que mostrar por aqui; ela não tem cópia da regra."""
    r = cliente.get("/destinos").json()
    assert r["padrao"] == "otrs" and r["por_empresa"] == {UAI: "flowisp"}
    assert r["url_tarefas_flowisp"] == "https://flowisp.uaitelecom.com.br/dashboard/tasks"


def test_responsaveis_pela_api_e_502_quando_o_flowisp_falha(cliente, monkeypatch):
    import api
    lista = {"time": "INFRA", "responsaveis": [{"id": DOUGLAS, "nome": "Douglas Batista"}],
             "padrao": [DOUGLAS]}
    monkeypatch.setattr(api, "responsaveis_do_time", lambda config: lista)
    assert cliente.get("/flowisp/responsaveis").json() == lista

    def recusa(config):
        raise fl.LoginRecusado("O FlowISP recusou o e-mail ou a senha.")
    monkeypatch.setattr(api, "responsaveis_do_time", recusa)
    r = cliente.get("/flowisp/responsaveis")
    assert r.status_code == 502 and "recusou o e-mail" in r.json()["detail"]


def test_agendamento_diz_o_destino(cliente, core, uai):
    uai_id = cliente.post("/agendamentos", json=_corpo_api(core, UAI, responsaveis=[DOUGLAS])).json()["id"]
    onnet_id = cliente.post("/agendamentos", json=_corpo_api(core, "OnNet")).json()["id"]
    assert cliente.get(f"/agendamentos/{uai_id}").json()["destino"] == "flowisp"
    assert cliente.get(f"/agendamentos/{onnet_id}").json()["destino"] == "otrs"
