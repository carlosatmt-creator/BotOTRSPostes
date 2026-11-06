# -*- coding: utf-8 -*-
"""As conexões SQLite fecham, esperam o bastante e seguem migrando sempre.

Até 16/10/2026 os quatro helpers devolviam a conexão crua, e o `with` de quem
chamava era o do sqlite3 — que faz commit/rollback e NÃO fecha. Quem fechava
era a contagem de referências do CPython, por acidente de implementação.
"""
import os
import sqlite3

import pytest

import core.banco as banco_mod
import core.usuarios as usuarios_mod

HELPERS = [
    ("historico", lambda: banco_mod._conexao_historico()),
    ("notificacoes", lambda: banco_mod._conexao_notificacoes()),
    ("agendamentos", lambda: banco_mod._conexao_agendamentos()),
    ("usuarios", lambda: usuarios_mod._conexao()),
]


@pytest.mark.parametrize("nome, abrir", HELPERS, ids=[h[0] for h in HELPERS])
def test_a_conexao_fecha_ao_sair_do_with(core, nome, abrir):
    with abrir() as conn:
        conn.execute("SELECT 1")

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


@pytest.mark.parametrize("nome, abrir", HELPERS, ids=[h[0] for h in HELPERS])
def test_a_conexao_fecha_mesmo_quando_o_bloco_levanta(core, nome, abrir):
    """E desfaz o que o bloco escreveu: o `with` interno segue sendo a
    transação, não só o fechamento."""
    with pytest.raises(RuntimeError):
        with abrir() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS t (x)")
            conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("falhou no meio")

    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    with banco_mod._conexao_historico() as outra:
        assert outra.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0, \
            "o INSERT de um bloco que levantou ficou gravado"


@pytest.mark.parametrize("nome, abrir", HELPERS, ids=[h[0] for h in HELPERS])
def test_espera_o_outro_processo_por_30s(core, monkeypatch, nome, abrir):
    """O padrão do sqlite3 é 5s, com três processos escrevendo no arquivo."""
    vistos = []
    original = sqlite3.connect

    def espiao(*a, **k):
        vistos.append(k.get("timeout"))
        return original(*a, **k)

    monkeypatch.setattr(sqlite3, "connect", espiao)
    with abrir():
        pass

    assert vistos == [30]


def test_backup_restaurado_ganha_as_colunas_sem_reiniciar(core):
    """Por que o schema NÃO é cacheado por caminho, como a auditoria sugeria.

    O rollback do deploy restaura o `.db` com o processo rodando. Um backup de
    antes de uma coluna nova não a tem; com o cache, nenhuma conexão voltaria
    a conferir e toda consulta àquela coluna quebraria até alguém reiniciar.
    """
    with banco_mod._conexao_historico():
        pass
    # "restaura" um banco da época em que a tabela tinha só 4 colunas
    os.remove(banco_mod.HISTORICO_DB_PATH)
    velho = sqlite3.connect(banco_mod.HISTORICO_DB_PATH)
    velho.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                  " data_criacao TEXT NOT NULL, assunto TEXT NOT NULL,"
                  " chamado_pai TEXT, chamado_filho TEXT)")
    velho.commit()
    velho.close()

    banco_mod.salvar_chamado_historico("depois do restore", "1", "2")

    # O filho ("2") está aberto, então o pai ("1") não precisa ser consultado.
    assert banco_mod.numeros_para_verificar() == ["2"]
