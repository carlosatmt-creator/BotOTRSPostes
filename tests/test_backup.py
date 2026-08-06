"""Backup do histórico.

O que estes testes protegem, e por quê: um backup que ninguém abre é fé, não
backup. Aqui a cópia é sempre aberta e lida — é o mesmo que o script faz antes
de considerar o backup bom.
"""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import backup_historico as bkp  # noqa: E402


@pytest.fixture
def banco(tmp_path):
    """Um `historico.db` de mentira, com a tabela que o script confere."""
    caminho = tmp_path / "historico.db"
    with sqlite3.connect(caminho) as conn:
        conn.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY, assunto TEXT)")
        conn.executemany("INSERT INTO chamados (assunto) VALUES (?)",
                         [(f"Troca de postes {n}",) for n in range(7)])
    return caminho


def test_a_copia_abre_e_traz_os_mesmos_dados(banco, tmp_path):
    destino = tmp_path / "backups"
    resumo = bkp.fazer_backup(str(banco), str(destino))

    copia = destino / resumo["arquivo"]
    assert copia.is_file()
    assert resumo["chamados"] == 7

    with sqlite3.connect(copia) as conn:
        assert conn.execute("SELECT COUNT(*) FROM chamados").fetchone()[0] == 7


def test_backup_com_escrita_em_curso_nao_sai_pela_metade(banco, tmp_path):
    """É o motivo de usar a API de backup do SQLite em vez de `cp`.

    São três processos escrevendo no mesmo arquivo em produção. Com uma
    transação aberta no meio, a cópia tem que refletir o último estado
    CONFIRMADO — nunca a escrita pela metade.
    """
    conn = sqlite3.connect(banco)
    conn.execute("BEGIN")
    conn.execute("INSERT INTO chamados (assunto) VALUES ('nao confirmado')")
    try:
        resumo = bkp.fazer_backup(str(banco), str(tmp_path / "backups"))
    finally:
        conn.rollback()
        conn.close()

    assert resumo["chamados"] == 7, "a linha não confirmada não podia entrar"


def test_rotacao_deixa_so_os_mais_recentes(banco, tmp_path):
    destino = tmp_path / "backups"
    destino.mkdir()
    # Backups velhos, com nomes que ordenam como os de verdade (carimbo ISO).
    for dia in range(1, 6):
        (destino / f"{bkp.PREFIXO}2026010{dia}-030000{bkp.SUFIXO}").write_bytes(b"x")

    resumo = bkp.fazer_backup(str(banco), str(destino), manter=3)

    restantes = sorted(f for f in os.listdir(destino) if f.startswith(bkp.PREFIXO))
    assert len(restantes) == 3
    assert resumo["arquivo"] in restantes, "o backup recém-criado nunca pode ser o apagado"
    assert restantes[0] == f"{bkp.PREFIXO}20260104-030000{bkp.SUFIXO}", "apagou do mais velho"


def test_copia_ruim_e_descartada_e_nao_dispara_rotacao(banco, tmp_path, monkeypatch):
    """O caso que separa backup de teatro de backup.

    Se a verificação falhar, o pior desfecho possível é a rotação rodar assim
    mesmo: os backups BONS de ontem seriam apagados para dar lugar ao arquivo
    ruim de hoje. Aqui a falha tem que deixar tudo como estava.
    """
    destino = tmp_path / "backups"
    destino.mkdir()
    bom = destino / f"{bkp.PREFIXO}20260101-030000{bkp.SUFIXO}"
    bom.write_bytes(b"backup bom de ontem")

    monkeypatch.setattr(bkp, "conferir", lambda _c: (False, "banco corrompido", 0))
    with pytest.raises(RuntimeError, match="verificação"):
        bkp.fazer_backup(str(banco), str(destino), manter=1)

    assert bom.is_file(), "o backup bom não podia ser apagado por causa de um ruim"
    assert not [f for f in os.listdir(destino) if f.endswith(".parcial")], \
        "o arquivo parcial tinha que ser removido"
    assert len(os.listdir(destino)) == 1, "nenhum arquivo novo podia sobrar"


def test_sem_banco_de_origem_falha_alto(tmp_path):
    """Silêncio aqui viraria 'o backup roda todo dia' com pasta vazia."""
    with pytest.raises(FileNotFoundError):
        bkp.fazer_backup(str(tmp_path / "nao-existe.db"), str(tmp_path / "backups"))


def test_marcador_diz_quando_foi_o_ultimo(banco, tmp_path):
    """Carimbo que um `/saude` pode ler depois para alarmar backup atrasado."""
    import json

    destino = tmp_path / "backups"
    bkp.fazer_backup(str(banco), str(destino))

    marcador = json.loads((destino / bkp.MARCADOR).read_text(encoding="utf-8"))
    assert marcador["chamados"] == 7
    assert marcador["quando"].startswith("20")
    assert marcador["arquivo"].startswith(bkp.PREFIXO)
