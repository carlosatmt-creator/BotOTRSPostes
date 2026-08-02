"""Persistência dos chamados agendados.

Cobre gravação, listagem, remarcação, cancelamento e — o mais importante — que
os anexos de um agendamento sobrevivem à varredura de 24h de `temp_uploads/` e
que a criação da tabela nova não estraga um banco que já tem dados.
"""
import json
import os
import sqlite3
from datetime import timedelta

import pytest


def _cria(app, dados, dias=5, anexos=None, whats=False, obra="20/08/2026"):
    quando = app.agora_br() + timedelta(days=dias)
    return app.criar_agendamento(quando, dados, anexos or [], whats, obra), quando


@pytest.fixture
def anexo(temp_uploads):
    caminho = os.path.join(temp_uploads, "foto_local.png")
    with open(caminho, "wb") as f:
        f.write(b"\x89PNG conteudo de teste")
    return caminho


# --------------------------------------------------------------------------
# Gravação
# --------------------------------------------------------------------------
def test_grava_com_todos_os_campos(app, dados_validos, anexo):
    ag_id, quando = _cria(app, dados_validos, anexos=[anexo], whats=True)
    ag = app.obter_agendamento(ag_id)

    assert ag["status"] == app.AG_PENDENTE
    assert ag["enviar_whats"] == 1
    assert ag["data_obra"] == "20/08/2026"
    assert json.loads(ag["dados_json"])["cidade"] == "Patos de Minas"
    assert ag["executar_em"].startswith(quando.strftime("%Y-%m-%d"))


def test_executar_em_e_ordenavel_como_texto(app, dados_validos):
    """ISO-8601 com offset fixo: comparar string equivale a comparar data.

    O histórico grava "DD/MM/YYYY HH:MM:SS", que é formato de exibição e
    ordenaria errado — por isso o agendamento não reaproveita aquele formato.
    """
    ag_id, _ = _cria(app, dados_validos)
    executar_em = app.obter_agendamento(ag_id)["executar_em"]
    assert "-03:00" in executar_em
    assert executar_em[4] == "-" and executar_em[10] == "T"


def test_dados_json_nao_carrega_a_lista_de_arquivos(app, dados_validos, anexo):
    """Os caminhos vivem em `arquivos_json`; duplicar geraria divergência."""
    ag_id, _ = _cria(app, dados_validos, anexos=[anexo])
    ag = app.obter_agendamento(ag_id)
    assert "arquivos" not in json.loads(ag["dados_json"])
    assert len(json.loads(ag["arquivos_json"])) == 1


def test_anexo_sai_de_temp_uploads_e_vai_para_a_pasta_do_agendamento(app, dados_validos, anexo):
    ag_id, _ = _cria(app, dados_validos, anexos=[anexo])
    guardado = os.path.join(app.AGENDAMENTOS_ANEXOS_DIR, "foto_local.png")

    assert not os.path.exists(anexo), "não pode ficar em temp_uploads"
    assert os.path.isfile(guardado)
    assert json.loads(app.obter_agendamento(ag_id)["arquivos_json"]) == [guardado]


def test_anexo_de_agendamento_sobrevive_a_varredura_de_24h(app, dados_validos, anexo):
    """O teste que justifica a pasta separada.

    Um agendamento para daqui a 10 dias precisa que a foto da localização
    continue existindo. Se os anexos ficassem em `temp_uploads/`, a limpeza de
    órfãos os apagaria e o chamado nasceria sem imagem — exatamente o bug que a
    v1.14.0 corrigiu, ressuscitado por outro caminho.
    """
    _cria(app, dados_validos, anexos=[anexo])
    guardado = os.path.join(app.AGENDAMENTOS_ANEXOS_DIR, "foto_local.png")

    envelhecido = os.stat(guardado).st_mtime - 10 * 24 * 3600
    os.utime(guardado, (envelhecido, envelhecido))
    app.limpar_uploads_antigos(horas=24)

    assert os.path.isfile(guardado), "a varredura de temp_uploads/ não pode alcançar esta pasta"


# --------------------------------------------------------------------------
# Listagem, remarcação e cancelamento
# --------------------------------------------------------------------------
def test_lista_abertos_em_ordem_de_execucao(app, dados_validos):
    tarde, _ = _cria(app, dados_validos, dias=9)
    cedo, _ = _cria(app, dados_validos, dias=2)
    assert [a["id"] for a in app.listar_agendamentos(somente_abertos=True)] == [cedo, tarde]


def test_remarcar_muda_a_data(app, dados_validos):
    ag_id, _ = _cria(app, dados_validos)
    novo = app.agora_br() + timedelta(days=9)
    assert app.atualizar_datahora_agendamento(ag_id, novo) is True
    assert app.obter_agendamento(ag_id)["executar_em"].startswith(novo.strftime("%Y-%m-%d"))


def test_cancelar_encerra_e_apaga_o_anexo(app, dados_validos, anexo):
    ag_id, _ = _cria(app, dados_validos, anexos=[anexo])
    guardado = os.path.join(app.AGENDAMENTOS_ANEXOS_DIR, "foto_local.png")

    assert app.cancelar_agendamento(ag_id) is True
    assert app.obter_agendamento(ag_id)["status"] == app.AG_CANCELADO
    assert not os.path.exists(guardado)
    assert all(a["id"] != ag_id for a in app.listar_agendamentos(somente_abertos=True))


def test_encerrado_nao_volta_atras(app, dados_validos):
    """Cancelar/remarcar duas vezes não pode ressuscitar um agendamento."""
    ag_id, _ = _cria(app, dados_validos)
    app.cancelar_agendamento(ag_id)

    assert app.cancelar_agendamento(ag_id) is False
    assert app.atualizar_datahora_agendamento(ag_id, app.agora_br() + timedelta(days=3)) is False
    assert app.obter_agendamento(ag_id)["status"] == app.AG_CANCELADO


# --------------------------------------------------------------------------
# Limpeza e finalização
# --------------------------------------------------------------------------
def test_limpeza_remove_orfao_e_preserva_o_de_agendamento_aberto(app, dados_validos, anexo):
    _cria(app, dados_validos, anexos=[anexo])
    em_uso = os.path.join(app.AGENDAMENTOS_ANEXOS_DIR, "foto_local.png")
    orfao = os.path.join(app.AGENDAMENTOS_ANEXOS_DIR, "ninguem_referencia.png")
    with open(orfao, "wb") as f:
        f.write(b"x")

    app.limpar_anexos_agendamentos_orfaos()

    assert not os.path.exists(orfao)
    assert os.path.isfile(em_uso), "anexo de agendamento aberto não pode ser removido"


def test_finalizacao_grava_numeros_e_conta_tentativa(app, dados_validos):
    ag_id, _ = _cria(app, dados_validos)
    app._finalizar_agendamento(ag_id, app.AG_EXECUTADO, "2026080100123", "2026080100124")
    ag = app.obter_agendamento(ag_id)

    assert ag["status"] == app.AG_EXECUTADO
    assert (ag["chamado_pai"], ag["chamado_filho"]) == ("2026080100123", "2026080100124")
    assert ag["tentativas"] == 1
    assert ag["executado_em"]
    assert not app.listar_agendamentos(somente_abertos=True)


# --------------------------------------------------------------------------
# Migração
# --------------------------------------------------------------------------
def test_banco_antigo_ganha_a_tabela_sem_perder_dados(app, tmp_path, monkeypatch):
    """Simula o banco de produção, que só tinha `chamados` com dados reais.

    Na v1.18.0 isso valia 57 registros de produção: a tabela nova precisa
    aparecer sem encostar no que já existia, e o histórico tem que seguir
    gravando no mesmo arquivo.
    """
    antigo = tmp_path / "antigo.db"
    conn = sqlite3.connect(antigo)
    conn.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 " data_criacao TEXT NOT NULL, assunto TEXT NOT NULL,"
                 " chamado_pai TEXT, chamado_filho TEXT)")
    conn.execute("INSERT INTO chamados (data_criacao, assunto) VALUES (?, ?)",
                 ("01/07/2026 10:00", "chamado que já existia"))
    conn.commit()
    conn.close()

    monkeypatch.setattr(app, "HISTORICO_DB_PATH", str(antigo))
    app.listar_agendamentos()          # é aqui que a tabela nova nasce
    app.salvar_chamado_historico("gravado depois da migração", "1", "2")

    conferencia = sqlite3.connect(antigo)
    tabelas = {r[0] for r in conferencia.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "agendamentos" in tabelas
    assert conferencia.execute("SELECT count(*) FROM chamados").fetchone()[0] == 2
    conferencia.close()
