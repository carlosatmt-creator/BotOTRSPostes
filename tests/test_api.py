"""API HTTP sobre o núcleo.

Usa o TestClient do FastAPI, então nada sobe servidor de verdade nem toca o
OTRS. O isolamento do banco vem da fixture `core`, como no resto da suíte.
"""
from datetime import timedelta

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture
def cliente(core, monkeypatch):
    """TestClient com o núcleo já isolado em diretório temporário.

    O `api` é importado DEPOIS da fixture `core` para que os monkeypatches de
    caminho já estejam valendo quando o módulo resolver seus imports.
    """
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste"})
    return c


@pytest.fixture
def corpo_valido(core):
    obra = (core.agora_br() + timedelta(days=6)).date()
    return {
        "empresa": "OnNet",
        "cidade": "Patos de Minas",
        "data_obra": obra.isoformat(),
        "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
        "localizacao": "https://maps.google.com/?q=-18.57,-46.51",
        "horario": "08:00 às 17:00",
    }


# ---------------------------------------------------------------- leitura
def test_saude_responde(cliente):
    r = cliente.get("/saude")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert "agendamentos_abertos" in r.json()


def test_cidades_lista_e_filtra(cliente):
    todas = cliente.get("/cidades").json()
    assert "OnNet" in todas and "Sempre" in todas

    so_onnet = cliente.get("/cidades", params={"empresa": "OnNet"}).json()
    assert set(so_onnet) == {"OnNet"}
    assert cliente.get("/cidades", params={"empresa": "Inexistente"}).status_code == 404


def test_leitura_de_horario_expoe_o_parsing(cliente):
    r = cliente.get("/horario/leitura", params={"texto": "Das 8 às 17h"}).json()
    assert r["horario_lido"] == "08:00"

    r = cliente.get("/horario/leitura", params={"texto": "Não informado"}).json()
    assert r["horario_lido"] is None, "None diz que a hora é padrão, não lida"
    assert r["usado"] == "07:00"


# ---------------------------------------------------------------- criação
def test_cria_agendamento_sugerindo_d_menos_1(cliente, corpo_valido, core):
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 201, r.text
    corpo = r.json()

    assert corpo["status"] == core.AG_PENDENTE
    assert corpo["cidade"] == "Patos de Minas"
    assert corpo["regiao"] == "Alto Paranaíba", "a regional tem que vir do cidades.json"
    assert corpo["executar_em"].startswith(
        (core.agora_br() + timedelta(days=5)).strftime("%Y-%m-%d")), "D-1 da obra"
    assert corpo["executar_em"][11:16] == "08:00", "hora lida do texto livre"


def test_executar_em_explicito_manda_mais_que_a_sugestao(cliente, corpo_valido, core):
    escolhido = (core.agora_br() + timedelta(days=2)).replace(microsecond=0)
    corpo_valido["executar_em"] = escolhido.isoformat()
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 201
    assert r.json()["executar_em"].startswith(escolhido.strftime("%Y-%m-%dT%H:%M"))


def test_recusa_agendamento_no_passado(cliente, corpo_valido, core):
    corpo_valido["executar_em"] = (core.agora_br() - timedelta(hours=1)).isoformat()
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 422
    assert "futuro" in r.json()["detail"]


def test_recusa_cidade_que_nao_e_da_empresa(cliente, corpo_valido):
    corpo_valido["cidade"] = "Cidade Que Nao Existe"
    r = cliente.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 422
    assert "não é válida" in r.json()["detail"]


def test_pydantic_barra_assunto_curto(cliente, corpo_valido):
    corpo_valido["assunto"] = "abc"
    assert cliente.post("/agendamentos", json=corpo_valido).status_code == 422


# ---------------------------------------------------------------- consulta e cancelamento
def test_lista_e_obtem_o_que_foi_criado(cliente, corpo_valido):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]

    lista = cliente.get("/agendamentos").json()
    assert [a["id"] for a in lista] == [ag_id]
    assert cliente.get(f"/agendamentos/{ag_id}").json()["id"] == ag_id
    assert cliente.get("/agendamentos/9999").status_code == 404


def test_cancela_uma_vez_so(cliente, corpo_valido, core):
    ag_id = cliente.post("/agendamentos", json=corpo_valido).json()["id"]

    assert cliente.delete(f"/agendamentos/{ag_id}").status_code == 200
    assert core.obter_agendamento(ag_id)["status"] == core.AG_CANCELADO
    assert cliente.delete(f"/agendamentos/{ag_id}").status_code == 409, \
        "cancelar de novo tem que ser conflito, não sucesso silencioso"


def test_a_api_nao_abre_chamado_na_hora(cliente, corpo_valido, robo):
    """Criar chamado leva 2-4 min de Selenium e não cabe numa requisição HTTP.

    Quem dispara é o executor. Se algum dia surgir uma rota que abra na hora,
    este teste falha e obriga a pensar no assunto de novo.
    """
    cliente.post("/agendamentos", json=corpo_valido)
    assert robo.chamadas == [], "a API não pode acionar o robô"


# ---------------------------------------------------------------- segurança
def test_escrita_exige_o_token_certo(core, corpo_valido, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "segredo-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)

    assert c.get("/saude").status_code == 200, "leitura continua livre"
    assert c.post("/agendamentos", json=corpo_valido).status_code == 401
    assert c.post("/agendamentos", json=corpo_valido,
                  headers={"X-API-Key": "errado"}).status_code == 401

    r = c.post("/agendamentos", json=corpo_valido, headers={"X-API-Key": "segredo-de-teste"})
    assert r.status_code == 201


def test_sem_token_configurado_a_escrita_fica_desligada(core, corpo_valido, monkeypatch):
    """Recusar é melhor que abrir por omissão.

    A primeira versão liberava quando a origem parecia localhost — atrás de um
    proxy reverso isso valeria para qualquer um.
    """
    monkeypatch.delenv("OTRS_API_TOKEN", raising=False)
    import api
    c = fastapi_testclient.TestClient(api.app)

    assert c.get("/saude").status_code == 200
    r = c.post("/agendamentos", json=corpo_valido)
    assert r.status_code == 503
    assert "OTRS_API_TOKEN" in r.json()["detail"]
