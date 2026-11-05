# -*- coding: utf-8 -*-
"""O backup guarda também o que o banco não guarda: fotos vivas e configs.

Restaurar só o `historico.db` deixava para trás as fotos dos agendamentos ainda
por executar (o chamado nascia sem a localização, e ninguém sabia) e o
`notificacoes.json` (sem ele o alarme de "chamado sem aviso" acende com a
Evolution sã). O `.env` fica fora de propósito: tem a senha do OTRS.
"""
import json
import os
import sqlite3
import sys
import tarfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import backup_historico as bkp  # noqa: E402


@pytest.fixture
def app(tmp_path):
    """A raiz da aplicação: `logs/historico.db`, `agendamentos_anexos/`, jsons e `.env`."""
    raiz = tmp_path / "app"
    (raiz / "logs").mkdir(parents=True)
    (raiz / "agendamentos_anexos").mkdir()
    (raiz / "notificacoes.json").write_text('{"supervisores": {}}', encoding="utf-8")
    (raiz / "cidades.json").write_text('{"OnNet": {}}', encoding="utf-8")
    (raiz / ".env").write_text("SENHA=segredo-do-otrs\n", encoding="utf-8")
    return raiz


def _foto(app, nome):
    caminho = app / "agendamentos_anexos" / nome
    caminho.write_bytes(b"\x89PNG " + nome.encode())
    return str(caminho)       # o banco guarda o caminho absoluto, como em produção


def _banco(app, agendamentos):
    """`agendamentos`: [(status, chamado_pai, [fotos])]."""
    caminho = app / "logs" / "historico.db"
    if caminho.exists():
        caminho.unlink()
    conn = sqlite3.connect(caminho)
    try:
        with conn:
            conn.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY, assunto TEXT)")
            conn.execute("INSERT INTO chamados (assunto) VALUES ('x')")
            conn.execute("CREATE TABLE agendamentos (id INTEGER PRIMARY KEY, status TEXT,"
                         " chamado_pai TEXT, arquivos_json TEXT)")
            for status, pai, fotos in agendamentos:
                conn.execute("INSERT INTO agendamentos (status, chamado_pai, arquivos_json)"
                             " VALUES (?, ?, ?)", (status, pai, json.dumps(fotos)))
    finally:
        conn.close()
    return caminho


def _backup(app, destino, **kw):
    return bkp.fazer_backup(str(app / "logs" / "historico.db"), str(destino), **kw)


def _membros(destino, resumo):
    with tarfile.open(destino / resumo["complemento"]["arquivo"]) as t:
        return sorted(t.getnames())


def test_o_backup_traz_configs_e_fotos_vivas(app, tmp_path):
    destino = tmp_path / "bk"
    f1, f2 = _foto(app, "a.png"), _foto(app, "b.png")
    _banco(app, [("pendente", None, [f1]), ("executando", None, [f2])])

    resumo = _backup(app, destino)

    assert _membros(destino, resumo) == [
        "agendamentos_anexos/a.png", "agendamentos_anexos/b.png",
        "cidades.json", "notificacoes.json"]
    assert resumo["complemento"]["ausentes"] == []


@pytest.mark.parametrize("status, pai, entra", [
    ("pendente", None, True),
    ("revisao", None, True),
    ("executando", None, True),
    ("erro", None, True),              # reabrível: ainda vai precisar da foto
    ("erro", "2026110562000001", False),   # com pai não reabre: a foto já está no pai
    ("executado", "2026110562000001", False),
    ("cancelado", None, False),
])
def test_so_a_foto_de_quem_ainda_vai_usar(app, tmp_path, status, pai, entra):
    destino = tmp_path / "bk"
    _banco(app, [(status, pai, [_foto(app, "x.png")])])

    resumo = _backup(app, destino)

    assert ("agendamentos_anexos/x.png" in _membros(destino, resumo)) is entra


def test_o_env_nunca_entra(app, tmp_path):
    """Tem a senha do OTRS: um backup que a carregue vira o segredo mais fácil de vazar."""
    destino = tmp_path / "bk"
    _banco(app, [("pendente", None, [_foto(app, "a.png")])])

    resumo = _backup(app, destino)

    assert not any(".env" in m for m in _membros(destino, resumo))
    with tarfile.open(destino / resumo["complemento"]["arquivo"]) as t:
        for m in t.getmembers():
            if m.isfile():
                assert b"segredo-do-otrs" not in t.extractfile(m).read()


def test_foto_que_o_banco_cita_e_o_disco_perdeu_fica_registrada(app, tmp_path):
    destino = tmp_path / "bk"
    _banco(app, [("pendente", None, [str(app / "agendamentos_anexos" / "sumiu.png")])])

    resumo = _backup(app, destino)

    assert resumo["complemento"]["ausentes"] == ["agendamentos_anexos/sumiu.png"]


def test_notificacoes_json_ausente_nao_derruba_nada(app, tmp_path):
    """O arquivo pode não existir (cai no padrão do `.env`)."""
    (app / "notificacoes.json").unlink()
    _banco(app, [])

    resumo = _backup(app, tmp_path / "bk")

    assert resumo["complemento"]["ausentes"] == ["notificacoes.json"]


def test_caminho_com_pasta_nao_escapa_da_pasta_de_anexos(app, tmp_path):
    """O banco guarda o que o servidor gravou, mas só o NOME é usado."""
    (app.parent / "segredo.txt").write_text("fora", encoding="utf-8")
    _banco(app, [("pendente", None, ["../../segredo.txt"])])
    destino = tmp_path / "bk"

    resumo = _backup(app, destino)

    assert not any("segredo" in m for m in _membros(destino, resumo))


def test_falha_no_complemento_nao_custa_o_backup_do_banco(app, tmp_path, monkeypatch):
    """O banco é o dado insubstituível; uma foto que sumiu não pode derrubá-lo."""
    destino = tmp_path / "bk"
    _banco(app, [("pendente", None, [_foto(app, "a.png")])])

    def estoura(*_a, **_k):
        raise OSError("disco cheio")

    monkeypatch.setattr(bkp, "fazer_complemento", estoura)

    resumo = _backup(app, destino)

    assert resumo["complemento"]["erro"].startswith("OSError")
    assert [f for f in os.listdir(destino) if f.endswith(".db")], "o banco ficou salvo"


def _copia_verificada(app, destino):
    destino.mkdir(exist_ok=True)
    return bkp.copiar(str(app / "logs" / "historico.db"), str(destino / "copia.db"))


def test_pacote_ilegivel_e_descartado_e_nao_deixa_parcial(app, tmp_path, monkeypatch):
    """O pacote é ESCRITO e só falha na RELEITURA — o caso que importa: o
    `.parcial` já existe em disco e precisa sumir."""
    destino = tmp_path / "bk"
    _banco(app, [("pendente", None, [_foto(app, "a.png")])])
    copia = _copia_verificada(app, destino)
    real = tarfile.open

    def abrir(nome, modo="r", **kw):
        if modo.startswith("r"):
            raise tarfile.ReadError("gzip truncado")
        return real(nome, modo, **kw)

    monkeypatch.setattr(bkp.tarfile, "open", abrir)
    with pytest.raises(tarfile.ReadError):
        bkp.fazer_complemento(copia, str(app), str(destino), "20261105-000000")

    assert not [f for f in os.listdir(destino) if "arquivos-" in f]


def test_pacote_que_nao_traz_o_que_devia_e_recusado(app, tmp_path, monkeypatch):
    """A conferência não é só "abre": compara o que entrou com o que devia entrar."""
    destino = tmp_path / "bk"
    _banco(app, [("pendente", None, [_foto(app, "a.png")])])
    copia = _copia_verificada(app, destino)
    real = tarfile.open

    class Furado:
        """Escreve o pacote, mas deixa o `cidades.json` cair no caminho."""
        def __init__(self, t):
            self.t = t

        def add(self, caminho, arcname=None):
            if arcname != "cidades.json":
                self.t.add(caminho, arcname=arcname)

        def __enter__(self):
            self.t.__enter__()
            return self

        def __exit__(self, *a):
            return self.t.__exit__(*a)

    def abrir(nome, modo="r", **kw):
        t = real(nome, modo, **kw)
        return Furado(t) if modo.startswith("w") else t

    monkeypatch.setattr(bkp.tarfile, "open", abrir)
    with pytest.raises(RuntimeError, match="não traz o que deveria"):
        bkp.fazer_complemento(copia, str(app), str(destino), "20261105-000000")

    assert not [f for f in os.listdir(destino) if "arquivos-" in f]


def test_a_rotacao_do_complemento_acompanha_a_do_banco(app, tmp_path):
    destino = tmp_path / "bk"
    _banco(app, [])
    import time
    for _ in range(4):
        _backup(app, destino, manter=2)
        time.sleep(1.1)   # o carimbo leva segundos

    assert len([f for f in os.listdir(destino) if f.startswith("arquivos-")]) == 2
    assert len([f for f in os.listdir(destino) if f.endswith(".db")]) == 2


def test_parcial_do_complemento_abandonado_e_limpo(app, tmp_path):
    destino = tmp_path / "bk"
    destino.mkdir()
    resto = destino / "arquivos-20260101-000000.tar.gz.parcial"
    resto.write_bytes(b"x" * 100)
    _banco(app, [])

    _backup(app, destino)

    assert not resto.exists()


def test_o_complemento_so_sai_do_banco_bom(app, tmp_path):
    """Backup SUSPEITO não gera complemento: o pacote seria de um estado duvidoso."""
    destino = tmp_path / "bk"
    _banco(app, [])
    conn = sqlite3.connect(app / "logs" / "historico.db")
    with conn:
        conn.executemany("INSERT INTO chamados (assunto) VALUES (?)", [("x",)] * 20)
    conn.close()
    _backup(app, destino)
    antes = sorted(f for f in os.listdir(destino) if f.startswith("arquivos-"))
    _banco(app, [])
    conn = sqlite3.connect(app / "logs" / "historico.db")
    with conn:
        conn.execute("DELETE FROM chamados")
    conn.close()

    with pytest.raises(bkp.BackupSuspeito):
        _backup(app, destino)

    assert sorted(f for f in os.listdir(destino) if f.startswith("arquivos-")) == antes
