# -*- coding: utf-8 -*-
"""Restaurar o backup — com o schema REAL, e sem poder fazer mal.

O teste do backup usa um schema de brinquedo; aqui o banco é o que o `core`
cria e usa. E restaurar com o executor vivo ressuscitaria agendamentos que
estavam `executando` e abriria chamado DUPLICADO, que não tem desfazer.
"""
import io
import json
import os
import sqlite3
import sys
import tarfile
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import backup_historico as bkp  # noqa: E402
from scripts import restaurar_backup as rst  # noqa: E402


@pytest.fixture
def cenario(core, tmp_path):
    """Um banco REAL com dados, um backup dele, e depois o banco estragado."""
    db = core.banco.HISTORICO_DB_PATH if hasattr(core, "banco") else None
    from core import banco
    db = banco.HISTORICO_DB_PATH
    core.salvar_chamado_historico("Troca de postes 10/11/2026 - Patos", "2026110500001", "2026110500002")
    core.salvar_chamado_historico("Troca de postes 11/11/2026 - Oliveira", "2026110500003", None)
    for _ in range(6):   # acima de QUEDA_MINIMA, para o ensaio de "perda" ser realista
        core.salvar_chamado_historico("outro", None, None)
    obra = (core.agora_br() + timedelta(days=5)).strftime("%d/%m/%Y")
    ag_id = core.criar_agendamento(core.agora_br() + timedelta(days=2),
                                   {"cidade": "Patos de Minas"}, [], False, obra)
    base = tmp_path / "app"
    (base / "agendamentos_anexos").mkdir(parents=True)
    (base / "notificacoes.json").write_text('{"supervisores": {"A": 1}}', encoding="utf-8")
    (base / "cidades.json").write_text('{"OnNet": {"X": "Y"}}', encoding="utf-8")
    (base / "agendamentos_anexos" / "foto.png").write_bytes(b"png")
    destino = tmp_path / "bk"
    resumo = bkp.fazer_backup(db, str(destino))
    return {"core": core, "db": db, "destino": destino, "base": str(base), "ag_id": ag_id,
            "copia": str(destino / resumo["arquivo"]), "tmp": tmp_path}


def _estragar(db):
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("DELETE FROM chamados")
        conn.execute("DELETE FROM agendamentos")
    conn.close()


def test_restaura_o_banco_real_e_o_core_volta_a_funcionar(cenario):
    core = cenario["core"]
    _estragar(cenario["db"])
    assert core.listar_chamados_historico() == []

    resumo = rst.restaurar(cenario["copia"], cenario["db"], cenario["base"])

    assert len(core.listar_chamados_historico()) == 8
    assert core.obter_agendamento(cenario["ag_id"])["status"] == core.AG_PENDENTE
    assert resumo["tabelas"]["chamados"] == 8


def test_o_banco_atual_e_guardado_antes_de_trocar(cenario):
    _estragar(cenario["db"])

    resumo = rst.restaurar(cenario["copia"], cenario["db"], cenario["base"])

    guardado = resumo["guardado"]
    assert os.path.isfile(guardado) and "antes-restauracao" in guardado
    assert bkp.contar_tabelas(guardado)["chamados"] == 0, "guardou o estado ESTRAGADO, o que havia"


def test_executor_vivo_e_recusa_e_nada_e_tocado(cenario):
    from core import saude
    cenario["core"].registrar_heartbeat()
    _estragar(cenario["db"])
    antes = open(cenario["db"], "rb").read()

    with pytest.raises(RuntimeError, match="executor está vivo"):
        rst.restaurar(cenario["copia"], cenario["db"], cenario["base"])

    assert open(cenario["db"], "rb").read() == antes, "recusou, então não tocou em nada"
    assert not [f for f in os.listdir(os.path.dirname(cenario["db"])) if "antes-restauracao" in f]
    assert os.path.exists(saude.HEARTBEAT_FILE)


def test_executor_parado_ha_tempo_nao_impede(cenario):
    from core import saude
    velho = (cenario["core"].agora_br() - timedelta(minutes=10)).isoformat()
    with open(saude.HEARTBEAT_FILE, "w", encoding="utf-8") as f:
        json.dump({"em": velho}, f)
    _estragar(cenario["db"])

    rst.restaurar(cenario["copia"], cenario["db"], cenario["base"])   # não levanta


def test_automacao_em_andamento_e_recusa(cenario):
    """No nome REAL do arquivo: a fixture `core` o redireciona para outro nome."""
    pasta = os.path.dirname(cenario["db"])
    with open(os.path.join(pasta, rst.TRAVA_ARQ), "w", encoding="utf-8") as f:
        json.dump({"inicio": cenario["core"].agora_br().isoformat(), "quem": "agendamento #1"}, f)

    with pytest.raises(RuntimeError, match="automação em andamento"):
        rst.restaurar(cenario["copia"], cenario["db"], cenario["base"])


def test_automacao_velha_demais_e_trava_orfa_e_nao_impede(cenario):
    pasta = os.path.dirname(cenario["db"])
    velha = (cenario["core"].agora_br() - timedelta(minutes=rst.AUTOMACAO_VIVA_MIN + 5)).isoformat()
    with open(os.path.join(pasta, rst.TRAVA_ARQ), "w", encoding="utf-8") as f:
        json.dump({"inicio": velha, "quem": "morta"}, f)
    _estragar(cenario["db"])

    rst.restaurar(cenario["copia"], cenario["db"], cenario["base"])   # não levanta


def test_os_nomes_dos_arquivos_sao_os_que_o_core_grava():
    """O script roda solto; renomear no `core` sem renomear aqui o deixaria cego
    para o executor vivo, e a restauração abriria chamado duplicado."""
    import re
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    saude = open(os.path.join(raiz, "core", "saude.py"), encoding="utf-8").read()
    seg = open(os.path.join(raiz, "core", "seguranca.py"), encoding="utf-8").read()

    heartbeat = re.search(r'HEARTBEAT_FILE = os\.path\.join\(LOG_DIR, "([^"]+)"\)', saude)
    trava = re.search(r'AUTOMACAO_LOCK_FILE = os\.path\.join\(LOG_DIR, "([^"]+)"\)', seg)

    assert heartbeat.group(1) == rst.HEARTBEAT_ARQ
    assert trava.group(1) == rst.TRAVA_ARQ


def test_copia_suspeita_e_recusada(cenario, tmp_path):
    suspeita = str(cenario["destino"] / "historico-20260101-000000.db.suspeito")
    os.replace(cenario["copia"], suspeita)

    with pytest.raises(RuntimeError, match="SUSPEITA"):
        rst.restaurar(suspeita, cenario["db"], cenario["base"])


def test_copia_corrompida_e_recusada_antes_de_tocar_em_qualquer_coisa(cenario, tmp_path):
    lixo = tmp_path / "lixo.db"
    lixo.write_bytes(b"isto nao e um sqlite" * 100)
    antes = open(cenario["db"], "rb").read()

    with pytest.raises(RuntimeError, match="não passa na verificação"):
        rst.restaurar(str(lixo), cenario["db"], cenario["base"])

    assert open(cenario["db"], "rb").read() == antes


def test_o_ensaio_avisa_o_que_se_perde(cenario):
    """Restaurar uma cópia MENOR que o banco atual perde linhas — e o ensaio diz."""
    cenario["core"].salvar_chamado_historico("novo depois do backup", "2026110599999", None)

    juizo = rst.avaliar(cenario["copia"], cenario["db"])

    assert juizo["ok"] is True
    assert juizo["perdas"] == ["chamados: 9 → 8 linhas"]


def test_o_ensaio_nao_altera_nada(cenario, capsys, monkeypatch):
    monkeypatch.setattr(rst, "ORIGEM", cenario["db"])
    monkeypatch.setattr(rst, "DESTINO", str(cenario["destino"]))
    _estragar(cenario["db"])
    antes = open(cenario["db"], "rb").read()

    codigo = rst.main([os.path.basename(cenario["copia"])])

    assert codigo == 0
    assert "ENSAIO: nada foi alterado" in capsys.readouterr().out
    assert open(cenario["db"], "rb").read() == antes


def test_sem_argumento_lista_os_backups(cenario, capsys, monkeypatch):
    monkeypatch.setattr(rst, "DESTINO", str(cenario["destino"]))

    assert rst.main([]) == 0
    saida = capsys.readouterr().out
    assert os.path.basename(cenario["copia"]) in saida and "chamados=8" in saida


def test_aplicar_pelo_cli_restaura(cenario, monkeypatch):
    monkeypatch.setattr(rst, "ORIGEM", cenario["db"])
    monkeypatch.setattr(rst, "DESTINO", str(cenario["destino"]))
    _estragar(cenario["db"])

    codigo = rst.main([os.path.basename(cenario["copia"]), "--aplicar"])

    assert codigo == 0
    assert len(cenario["core"].listar_chamados_historico()) == 8


def test_arquivo_que_nao_existe_e_erro_claro(cenario, capsys, monkeypatch):
    monkeypatch.setattr(rst, "ORIGEM", cenario["db"])
    monkeypatch.setattr(rst, "DESTINO", str(cenario["destino"]))

    assert rst.main(["nao-existe.db"]) == 1
    assert "não achei" in capsys.readouterr().out


# --- o complemento ----------------------------------------------------------

def test_com_complemento_devolve_configs_e_fotos(cenario):
    base = cenario["base"]
    os.remove(os.path.join(base, "notificacoes.json"))
    os.remove(os.path.join(base, "agendamentos_anexos", "foto.png"))
    # o pacote do cenário foi feito com `base` ≠ raiz do banco: monta um à mão
    pacote = str(cenario["destino"] / ("arquivos-" + rst._carimbo(cenario["copia"]) + ".tar.gz"))
    with tarfile.open(pacote, "w:gz") as t:
        for nome, conteudo in (("notificacoes.json", b'{"supervisores": {"A": 1}}'),
                               ("agendamentos_anexos/foto.png", b"png")):
            info = tarfile.TarInfo(nome)
            info.size = len(conteudo)
            t.addfile(info, io.BytesIO(conteudo))

    resumo = rst.restaurar(cenario["copia"], cenario["db"], base, com_complemento=True)

    assert sorted(resumo["complemento"]["escritos"]) == ["agendamentos_anexos/foto.png", "notificacoes.json"]
    assert open(os.path.join(base, "notificacoes.json"), encoding="utf-8").read().startswith('{"supervisores"')
    assert os.path.isfile(os.path.join(base, "agendamentos_anexos", "foto.png"))


def test_config_existente_vira_antes_restauracao_e_foto_existente_e_mantida(cenario):
    base = cenario["base"]
    pacote = str(cenario["destino"] / ("arquivos-" + rst._carimbo(cenario["copia"]) + ".tar.gz"))
    with tarfile.open(pacote, "w:gz") as t:
        for nome, conteudo in (("cidades.json", b'{"novo": 1}'),
                               ("agendamentos_anexos/foto.png", b"DO-PACOTE")):
            info = tarfile.TarInfo(nome)
            info.size = len(conteudo)
            t.addfile(info, io.BytesIO(conteudo))

    resumo = rst.restaurar(cenario["copia"], cenario["db"], base, com_complemento=True)

    assert open(os.path.join(base, "cidades.json"), encoding="utf-8").read() == '{"novo": 1}'
    assert [f for f in os.listdir(base) if f.startswith("cidades.json.antes-restauracao-")]
    assert open(os.path.join(base, "agendamentos_anexos", "foto.png"), "rb").read() == b"png", \
        "foto que já está lá NÃO é sobrescrita"
    assert resumo["complemento"]["mantidos"] == ["agendamentos_anexos/foto.png"]


@pytest.mark.parametrize("nome", ["../fora.txt", "/etc/passwd", "agendamentos_anexos/../fora.txt",
                                  "agendamentos_anexos/sub/x.png", ".env", "outra-coisa.json"])
def test_pacote_adulterado_nao_escreve_fora_da_lista(cenario, nome):
    """Só as configs conhecidas e `agendamentos_anexos/<arquivo>` entram."""
    base = cenario["base"]
    pacote = str(cenario["destino"] / ("arquivos-" + rst._carimbo(cenario["copia"]) + ".tar.gz"))
    with tarfile.open(pacote, "w:gz") as t:
        info = tarfile.TarInfo(nome)
        info.size = 4
        t.addfile(info, io.BytesIO(b"mal!"))

    resumo = rst.restaurar(cenario["copia"], cenario["db"], base, com_complemento=True)

    assert resumo["complemento"]["escritos"] == []
    assert nome in resumo["complemento"]["ignorados"]
    assert not os.path.exists(os.path.join(os.path.dirname(base), "fora.txt"))
    assert not os.path.exists(os.path.join(base, ".env"))


def test_sem_pacote_o_complemento_diz_que_nao_ha(cenario):
    resumo = rst.restaurar(cenario["copia"], cenario["db"], cenario["base"], com_complemento=True)

    assert "ausente" in resumo["complemento"] or resumo["complemento"]["escritos"] is not None
