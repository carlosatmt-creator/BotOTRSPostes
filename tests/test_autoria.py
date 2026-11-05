# -*- coding: utf-8 -*-
"""Quem fez a ação fica registrado.

O proxy conhecia o usuário logado, mas a API gravava ".env atualizado: SENHA"
sem autor — e a senha do OTRS foi trocada em 27/10/2026 sem ninguém saber
por quem. O PROXY escreve o nome (o navegador não o escolhe); a API só lê.
"""
import logging
import sqlite3
from datetime import timedelta

import pytest

fastapi_testclient = pytest.importorskip("fastapi.testclient")

from tests.test_web_server import ClienteFalso  # noqa: E402


# ------------------------------------------------------------------ o proxy
@pytest.fixture
def web(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import web_server
    monkeypatch.setattr(web_server, "COOKIE_SECURE", False)
    monkeypatch.setattr(web_server.httpx, "AsyncClient", ClienteFalso)
    ClienteFalso.ultima = {}
    return web_server


@pytest.fixture
def logado(web, core):
    from core import usuarios as u
    u.criar_usuario("joao", "senha-forte-456", u.PAPEL_OPERADOR)
    c = fastapi_testclient.TestClient(web.app)
    assert c.post("/auth/login", json={"usuario": "joao", "senha": "senha-forte-456"}).status_code == 200
    return c


def test_o_proxy_escreve_o_usuario_da_sessao(logado):
    logado.get("/api/historico")

    assert ClienteFalso.ultima["headers"]["X-Usuario-Sessao"] == "joao"


def test_o_navegador_nao_escolhe_quem_ele_e(logado):
    """Só `content-type` e `accept` passam do que o cliente manda; mesmo assim, o
    valor que chega à API tem de ser o da SESSÃO."""
    logado.get("/api/historico", headers={"X-Usuario-Sessao": "chefe"})

    enviados = ClienteFalso.ultima["headers"]
    chaves = [k for k in enviados if k.lower() == "x-usuario-sessao"]
    assert chaves == ["X-Usuario-Sessao"], f"o cabeçalho foi enviado mais de uma vez: {chaves}"
    assert enviados["X-Usuario-Sessao"] == "joao"
    assert "chefe" not in enviados.values()


def test_rota_livre_anonima_nao_leva_usuario(web):
    anonimo = fastapi_testclient.TestClient(web.app)

    anonimo.get("/api/saude")

    assert "X-Usuario-Sessao" not in ClienteFalso.ultima["headers"]


# ------------------------------------------------------------------- a API
@pytest.fixture
def api_cliente(core, monkeypatch):
    monkeypatch.setenv("OTRS_API_TOKEN", "token-de-teste")
    import api
    c = fastapi_testclient.TestClient(api.app)
    c.headers.update({"X-API-Key": "token-de-teste"})
    return c


@pytest.fixture
def corpo(core):
    obra = (core.agora_br() + timedelta(days=6)).date()
    return {"empresa": "OnNet", "cidade": "Patos de Minas", "data_obra": obra.isoformat(),
            "assunto": f"Troca de postes {obra.strftime('%d/%m/%Y')} - Patos de Minas",
            "localizacao": "https://maps.google.com/?q=0,0", "horario": "08:00"}


def test_o_agendamento_guarda_e_devolve_quem_criou(api_cliente, corpo):
    r = api_cliente.post("/agendamentos", json=corpo, headers={"X-Usuario-Sessao": "joao"})

    assert r.status_code == 201
    assert r.json()["criado_por"] == "joao"
    lido = [a for a in api_cliente.get("/agendamentos").json() if a["id"] == r.json()["id"]][0]
    assert lido["criado_por"] == "joao"


def test_a_execucao_imediata_tambem_guarda(api_cliente, core, corpo):
    corpo = {k: v for k, v in corpo.items() if k != "executar_em"}
    r = api_cliente.post("/execucoes", json=corpo, headers={"X-Usuario-Sessao": "maria"})

    assert r.status_code == 202
    assert core.obter_agendamento(r.json()["id"])["criado_por"] == "maria"


def test_sem_o_cabecalho_o_autor_fica_nulo_e_nao_um_ponto_de_interrogacao(api_cliente, corpo):
    """Quem entra direto na API não tem autor: "não sei" é NULL, não "?"."""
    r = api_cliente.post("/agendamentos", json=corpo)

    assert r.json()["criado_por"] is None


@pytest.mark.parametrize("bruto, esperado", [
    ("joao", "joao"),
    ("joao\nINFO falso", "joaoINFO falso"),
    ("joao\r\n[api] cancelado por chefe", "joao[api] cancelado por chefe"),
    ("x" * 200, "x" * 64),
    ("  ", "?"),
    ("", "?"),
])
def test_o_nome_e_limpo_para_nao_forjar_linha_de_log(bruto, esperado):
    import api
    assert api.quem_agiu(bruto) == esperado


def test_o_autor_aparece_no_log_de_cancelar(api_cliente, core, corpo, caplog):
    ag = api_cliente.post("/agendamentos", json=corpo).json()["id"]

    with caplog.at_level(logging.INFO):
        api_cliente.delete(f"/agendamentos/{ag}", headers={"X-Usuario-Sessao": "joao"})

    assert any(f"#{ag} cancelado por joao" in r.getMessage() for r in caplog.records)


def test_o_autor_aparece_no_log_da_config_sem_os_valores(api_cliente, caplog, monkeypatch, tmp_path):
    """É o jeito de saber quem trocou a senha do OTRS — e a senha NÃO vai ao log."""
    (tmp_path / ".env").write_text("USUARIO=robo\nSENHA=antiga\n", encoding="utf-8")
    monkeypatch.setenv("OTRS_PAINEL_TOKEN", "t")
    api_cliente.headers.update({"X-Painel-Token": "t"})
    monkeypatch.setattr("core.config.BASE_DIR", str(tmp_path), raising=False)

    with caplog.at_level(logging.INFO):
        r = api_cliente.put("/config", json={"SENHA": "senha-secretissima-123"},
                            headers={"X-Usuario-Sessao": "joao"})

    linhas = " ".join(rec.getMessage() for rec in caplog.records)
    assert r.status_code == 200, r.text
    assert ".env atualizado por joao: SENHA" in linhas
    assert "senha-secretissima-123" not in linhas


# ---------------------------------------------------------------- o schema
def test_banco_antigo_ganha_a_coluna_sem_perder_nada(core):
    """Banco de antes desta versão não tem `criado_por`; o ALTER condicional a cria."""
    from core import banco
    conn = sqlite3.connect(banco.HISTORICO_DB_PATH)
    with conn:
        conn.execute("CREATE TABLE agendamentos (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                     " criado_em TEXT NOT NULL, executar_em TEXT NOT NULL, status TEXT NOT NULL,"
                     " dados_json TEXT NOT NULL, arquivos_json TEXT, enviar_whats INTEGER DEFAULT 0,"
                     " data_obra TEXT, tentativas INTEGER DEFAULT 0, ultimo_erro TEXT,"
                     " executado_em TEXT, chamado_pai TEXT, chamado_filho TEXT)")
        conn.execute("INSERT INTO agendamentos (criado_em, executar_em, status, dados_json)"
                     " VALUES ('x', 'y', 'pendente', '{}')")
    conn.close()

    antigos = banco.listar_agendamentos()
    novo = banco.criar_agendamento(core.agora_br() + timedelta(days=1), {"cidade": "X"}, [], False,
                                   "01/01/2027", criado_por="joao")

    assert len(antigos) == 1 and antigos[0].get("criado_por") is None
    assert banco.obter_agendamento(novo)["criado_por"] == "joao"
