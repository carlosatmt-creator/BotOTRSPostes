# -*- coding: utf-8 -*-
"""Banco íntegro mas ENCOLHIDO não entra na rotação.

`conferir()` só prova que o arquivo abre. Um `historico.db` esvaziado (restauração
errada, arquivo trocado) passa no `integrity_check`, vira o backup do dia e, em
14 dias, a rotação apaga a última cópia saudável.
"""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import backup_historico as bkp  # noqa: E402

TABELAS = {
    "chamados": "id INTEGER PRIMARY KEY, assunto TEXT",
    "agendamentos": "id INTEGER PRIMARY KEY, status TEXT",
    "notificacoes_enviadas": "id INTEGER PRIMARY KEY, chamado TEXT",
    "usuarios": "id INTEGER PRIMARY KEY, usuario TEXT",
    "sessoes": "token_hash TEXT PRIMARY KEY",
}


def _banco(caminho, **linhas):
    """Recria o banco com `linhas` linhas em cada tabela citada (as outras, vazias)."""
    if os.path.exists(caminho):
        os.remove(caminho)
    # `with sqlite3.connect()` NÃO fecha a conexão (só a transação), e no
    # Windows um arquivo aberto não se apaga — o mesmo motivo do comentário em
    # `backup_historico.copiar()`.
    conn = sqlite3.connect(caminho)
    try:
        with conn:
            for nome, colunas in TABELAS.items():
                conn.execute(f"CREATE TABLE {nome} ({colunas})")
                for i in range(linhas.get(nome, 0)):
                    coluna = colunas.split()[0]
                    valor = f"x{i}" if "TEXT" in colunas.split(",")[0] else i + 1
                    conn.execute(f"INSERT INTO {nome} ({coluna}) VALUES (?)", (valor,))
    finally:
        conn.close()
    return caminho


@pytest.fixture
def ambiente(tmp_path):
    origem = tmp_path / "logs" / "historico.db"
    origem.parent.mkdir()
    destino = tmp_path / "backups"
    return origem, destino


def _backup(origem, destino, **kw):
    return bkp.fazer_backup(str(origem), str(destino), **kw)


def _dbs(destino):
    return sorted(f for f in os.listdir(destino) if f.endswith(".db"))


def test_primeiro_backup_nao_tem_com_o_que_comparar(ambiente):
    origem, destino = ambiente
    _banco(origem, chamados=0)

    resumo = _backup(origem, destino)

    assert resumo["tabelas"]["chamados"] == 0


def test_banco_esvaziado_nao_entra_na_rotacao(ambiente):
    """O caso: integrity_check ok, banco vazio. Com `manter=1` o backup do dia
    SUBSTITUIRIA o bom — era exatamente assim que a última cópia sumia."""
    origem, destino = ambiente
    _banco(origem, chamados=100, agendamentos=40, usuarios=3)
    bom = _backup(origem, destino, manter=1)["arquivo"]
    _banco(origem)   # esvaziado, mas íntegro

    with pytest.raises(bkp.BackupSuspeito) as erro:
        _backup(origem, destino, manter=1)

    assert "chamados: 100 → 0" in str(erro.value)
    assert _dbs(destino) == [bom], "a cópia boa não pode ter saído da rotação"
    suspeitos = [f for f in os.listdir(destino) if f.endswith(bkp.SUSPEITO)]
    assert len(suspeitos) == 1, "a cópia do banco encolhido fica guardada, fora da rotação"


def test_o_marcador_de_backup_bom_nao_e_tocado(ambiente):
    """É contra ele que as próximas rodadas comparam."""
    origem, destino = ambiente
    _banco(origem, chamados=100)
    _backup(origem, destino)
    antes = open(destino / bkp.MARCADOR, encoding="utf-8").read()
    _banco(origem)

    with pytest.raises(bkp.BackupSuspeito):
        _backup(origem, destino)

    assert open(destino / bkp.MARCADOR, encoding="utf-8").read() == antes


def test_o_alarme_e_gravado_nos_dois_lugares(ambiente):
    """Destino dos backups E pasta do banco: o `/saude` só enxerga a segunda."""
    origem, destino = ambiente
    _banco(origem, chamados=100)
    _backup(origem, destino)
    _banco(origem)

    with pytest.raises(bkp.BackupSuspeito):
        _backup(origem, destino)

    for pasta in (destino, origem.parent):
        dados = json.load(open(pasta / bkp.MARCADOR_SUSPEITO, encoding="utf-8"))
        assert "chamados: 100 → 0" in dados["detalhe"]


@pytest.mark.parametrize("antes, depois, suspeito", [
    (100, 98, False),   # poda legítima: ~2 por dia
    (100, 51, False),   # perdeu quase metade, ainda dentro
    (100, 49, True),    # perdeu mais da metade
    (10, 4, True),
    (3, 1, False),      # tabela pequena: excluir 2 usuários de 3 é normal
    (3, 0, True),       # mas VAZIAR é sempre suspeito
    (1, 0, True),
    (0, 0, False),      # banco novo
])
def test_o_limiar_da_queda(ambiente, antes, depois, suspeito):
    origem, destino = ambiente
    _banco(origem, chamados=antes)
    _backup(origem, destino)
    _banco(origem, chamados=depois)

    if suspeito:
        with pytest.raises(bkp.BackupSuspeito):
            _backup(origem, destino)
    else:
        _backup(origem, destino)


def test_sessoes_nao_contam(ambiente):
    """Expiram sozinhas: uma queda ali é o funcionamento normal."""
    origem, destino = ambiente
    _banco(origem, chamados=10, sessoes=50)
    _backup(origem, destino)
    _banco(origem, chamados=10, sessoes=0)

    _backup(origem, destino)   # não levanta


def test_qualquer_das_tabelas_duraveis_acende(ambiente):
    origem, destino = ambiente
    _banco(origem, chamados=10, agendamentos=30)
    _backup(origem, destino)
    _banco(origem, chamados=10, agendamentos=0)

    with pytest.raises(bkp.BackupSuspeito) as erro:
        _backup(origem, destino)

    assert "agendamentos: 30 → 0" in str(erro.value)


def test_marcador_antigo_so_com_chamados_tambem_serve(ambiente):
    """Marcador de antes desta versão não tem `tabelas`, só `chamados`."""
    origem, destino = ambiente
    os.makedirs(destino)
    with open(destino / bkp.MARCADOR, "w", encoding="utf-8") as f:
        json.dump({"quando": "2026-11-01T09:00:00-03:00", "chamados": 100}, f)
    _banco(origem)

    with pytest.raises(bkp.BackupSuspeito):
        _backup(origem, destino)


def test_voltar_ao_normal_apaga_o_alarme(ambiente):
    origem, destino = ambiente
    _banco(origem, chamados=100)
    _backup(origem, destino)
    _banco(origem)
    with pytest.raises(bkp.BackupSuspeito):
        _backup(origem, destino)
    assert os.path.exists(destino / bkp.MARCADOR_SUSPEITO)

    _banco(origem, chamados=101)   # restaurado
    _backup(origem, destino)

    for pasta in (destino, origem.parent):
        assert not os.path.exists(pasta / bkp.MARCADOR_SUSPEITO)


def test_so_a_ultima_copia_suspeita_fica(ambiente):
    """Senão o disco do backup enche de cópias de um banco vazio."""
    origem, destino = ambiente
    _banco(origem, chamados=100)
    _backup(origem, destino)
    _banco(origem)
    for _ in range(3):
        with pytest.raises(bkp.BackupSuspeito):
            _backup(origem, destino)
        # carimbos distintos: o nome leva segundos
        import time
        time.sleep(1.1)

    assert len([f for f in os.listdir(destino) if f.endswith(bkp.SUSPEITO)]) == 1


def test_tabela_que_nao_existe_e_ignorada(tmp_path):
    caminho = tmp_path / "x.db"
    conn = sqlite3.connect(caminho)
    conn.execute("CREATE TABLE chamados (id INTEGER)")
    conn.commit()
    conn.close()

    assert bkp.contar_tabelas(str(caminho)) == {"chamados": 0}


def test_a_poda_nao_roda_depois_de_um_backup_suspeito(monkeypatch):
    """`_uma_vez` só poda com o backup do dia verificado; suspeito não é."""
    podou = []

    def suspeito(*_a, **_k):
        raise bkp.BackupSuspeito("encolheu")

    monkeypatch.setattr(bkp, "fazer_backup", suspeito)
    monkeypatch.setattr(bkp, "podar_historico", lambda *a, **k: podou.append(1) or 0)

    assert bkp._uma_vez() is False
    assert podou == []


# --- o /api/saude -----------------------------------------------------------

@pytest.fixture
def saudavel(core, backup_recente):
    core.registrar_heartbeat()
    return core


def _marcar_suspeito(detalhe="chamados: 100 → 0 linhas"):
    from core import saude
    with open(saude.BACKUP_SUSPEITO, "w", encoding="utf-8") as f:
        json.dump({"quando": saude.agora_br().isoformat(timespec="seconds"),
                   "arquivo": "historico-x.db.suspeito", "detalhe": detalhe}, f)


def test_backup_suspeito_vira_503_com_o_detalhe(saudavel):
    assert saudavel.diagnostico()["ok"] is True
    _marcar_suspeito()

    diag = saudavel.diagnostico()

    assert diag["ok"] is False
    assert any("backup do banco" in p and "SUSPEITO" in p and "chamados: 100 → 0" in p
               for p in diag["problemas"]), diag["problemas"]
    assert diag["backup"]["suspeito"] == "chamados: 100 → 0 linhas"


def test_marcador_suspeito_corrompido_nao_derruba_o_diagnostico(saudavel):
    from core import saude
    with open(saude.BACKUP_SUSPEITO, "w", encoding="utf-8") as f:
        f.write("{lixo")

    assert saudavel.diagnostico()["ok"] is True
    assert saude.backup_suspeito() is None
