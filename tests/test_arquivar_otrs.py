"""Arquivamento do OTRS (02/12/2026): salvar o trabalho da OnNet/Sempre e
recomeçar as telas do zero para a Uai.

O que não pode falhar: nada da Uai sai, tudo do OTRS fica salvo FORA do banco
antes de sair, trabalho em aberto impede a operação, e o backup seguinte
aceita o banco menor em vez de acender o alarme de banco esvaziado.
"""
import json
import os
import sqlite3
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import arquivar_otrs as arq  # noqa: E402
from scripts import backup_historico as bkp  # noqa: E402

UAI_TAREFA = "bd063ccb-274c-4d9f-8501-34c79612e39f"


@pytest.fixture
def cenario(core, tmp_path):
    from core import banco
    import core.fechamento as fech
    db = banco.HISTORICO_DB_PATH
    for i in range(6):     # acima de QUEDA_MINIMA: a queda é das que acendem o alarme
        core.salvar_chamado_historico(f"Troca OnNet {i}", f"20261100000{i}", f"20261100100{i}")
    core.salvar_chamado_historico("Troca Uai", UAI_TAREFA, None, destino="flowisp")
    core.registrar_notificacao("202611001000", "Patos", "AP", "Ana", "5534", True)

    obra = (core.agora_br() + timedelta(days=5)).strftime("%d/%m/%Y")
    ids = {}
    for emp in ("OnNet", "Sempre", "Uai Telecom"):
        ids[emp] = core.criar_agendamento(core.agora_br() - timedelta(days=1),
                                          {"empresa": emp, "cidade": "X"}, [], False, obra)
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE agendamentos SET status='executado'")
    conn.close()
    with fech._conexao() as c:
        c.execute("INSERT INTO fechamentos (chamado_pai, modo, assunto, texto, pedido_em, status)"
                  " VALUES ('202611000000', 'automatico', 'a', 't', 'x', 'concluido')")
        c.execute("INSERT INTO respostas_filho (chamado_filho, status) VALUES ('202611001000', 'ok')")
    return {"core": core, "db": db, "destino": tmp_path / "bk", "ids": ids}


def _contar(db, tabela):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
    finally:
        conn.close()


def test_ensaio_conta_e_nao_toca_em_nada(cenario):
    r = arq.arquivar(cenario["db"], str(cenario["destino"]))
    assert r["ensaio"] is True
    assert r["sairia"]["chamados"] == 6 and r["sairia"]["agendamentos"] == 2
    assert _contar(cenario["db"], "chamados") == 7
    assert not cenario["destino"].exists(), "ensaio não escreve nem backup"


def test_aplicar_tira_o_otrs_guarda_tudo_e_a_uai_fica(cenario):
    core, db, destino = cenario["core"], cenario["db"], cenario["destino"]
    r = arq.arquivar(db, str(destino), aplicar=True)

    # A Uai ficou, e só ela.
    hist = core.listar_chamados_historico()
    assert [h["chamado_pai"] for h in hist] == [UAI_TAREFA]
    assert [a["id"] for a in core.listar_agendamentos(somente_abertos=False)] == \
        [cenario["ids"]["Uai Telecom"]]
    for t in ("notificacoes_enviadas", "fechamentos", "respostas_filho"):
        assert _contar(db, t) == 0, t

    # Tudo o que saiu está salvo fora do banco: cópia completa e arquivo morto.
    assert bkp.contar_tabelas(r["copia"])["chamados"] == 7, "a cópia é de ANTES"
    linhas = [json.loads(x) for x in open(r["arquivo_morto"], encoding="utf-8")]
    por_tabela = {}
    for linha in linhas:
        por_tabela[linha["tabela"]] = por_tabela.get(linha["tabela"], 0) + 1
    assert por_tabela == {"chamados": 6, "agendamentos": 2, "notificacoes_enviadas": 1,
                          "fechamentos": 1, "respostas_filho": 1}
    assert UAI_TAREFA not in open(r["arquivo_morto"], encoding="utf-8").read()
    planilha = open(r["planilhas"][1], encoding="utf-8-sig").read()
    assert "OnNet" in planilha and "Sempre" in planilha and "Uai" not in planilha

    # A cópia completa fica FORA da rotação de 14 dias: a rotação só enxerga
    # `historico-*.db`. (Rodar `rotacionar(destino, 0)` não provava nada — com
    # 0 ela não apaga coisa nenhuma; foi a mutação que mostrou.)
    nome = os.path.basename(r["copia"])
    assert not (nome.startswith(bkp.PREFIXO) and nome.endswith(bkp.SUFIXO))


def test_o_backup_seguinte_aceita_o_banco_menor(cenario):
    """Sem refazer a linha de base, o backup da madrugada acusaria banco
    esvaziado e o /saude daria 503 por uma redução decidida."""
    db, destino = cenario["db"], str(cenario["destino"])
    arq.arquivar(db, destino, aplicar=True)
    bkp.fazer_backup(db, destino)   # não levanta BackupSuspeito
    assert not os.path.exists(os.path.join(destino, bkp.MARCADOR_SUSPEITO))


def test_trabalho_do_otrs_em_aberto_recusa_e_nada_muda(cenario):
    conn = sqlite3.connect(cenario["db"])
    with conn:
        conn.execute("UPDATE agendamentos SET status='pendente' WHERE id=?",
                     (cenario["ids"]["Sempre"],))
    conn.close()
    with pytest.raises(RuntimeError, match="abertos"):
        arq.arquivar(cenario["db"], str(cenario["destino"]), aplicar=True)
    assert _contar(cenario["db"], "chamados") == 7
    assert not cenario["destino"].exists()


def test_agendamento_da_uai_aberto_nao_impede(cenario):
    conn = sqlite3.connect(cenario["db"])
    with conn:
        conn.execute("UPDATE agendamentos SET status='pendente' WHERE id=?",
                     (cenario["ids"]["Uai Telecom"],))
    conn.close()
    assert arq.arquivar(cenario["db"], str(cenario["destino"]))["ensaio"] is True
