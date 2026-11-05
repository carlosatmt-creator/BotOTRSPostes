# -*- coding: utf-8 -*-
"""O ambiente local sabe que não é o de produção.

Em 27/10/2026 o Python que criou o `.venv` foi desinstalado, e nada no
repositório dizia qual versão instalar. Produção, CI e Dockerfile rodam 3.11; a
máquina de desenvolvimento chegou a ter 3.14 — e passar numa não prova passar
na outra.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts import verificar  # noqa: E402

RAIZ = verificar.RAIZ


def _ler(*partes):
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as f:
        return f.read()


def test_a_versao_alvo_e_a_que_producao_ci_e_dockerfile_usam():
    """Uma verdade só: se um dos três mudar sem os outros, o aviso mentiria."""
    alvo = verificar.versao_alvo()
    assert alvo, ".python-version sumiu ou está vazio"

    assert re.search(rf"^FROM python:{re.escape(alvo)}\b", _ler("Dockerfile"), re.M), \
        f"o Dockerfile não roda Python {alvo}"
    ci = _ler(".github", "workflows", "testes.yml")
    versoes = re.findall(r'python-version: "([\d.]+)"', ci)
    assert versoes and set(versoes) == {alvo}, f"o CI roda {versoes}, o alvo é {alvo}"


@pytest.mark.parametrize("atual, alvo, avisa", [
    ("3.14", "3.11", True),
    ("3.12", "3.11", True),
    ("3.11", "3.11", False),
    (None, "3.11", False),      # sem como medir: não avisar é mais honesto que avisar errado
    ("3.14", None, False),
    (None, None, False),
])
def test_o_aviso_so_aparece_quando_as_versoes_diferem(atual, alvo, avisa):
    aviso = verificar.aviso_de_versao(atual, alvo)

    assert bool(aviso) is avisa
    if avisa:
        assert atual in aviso and alvo in aviso
        assert "criar_venv.ps1" in aviso, "o aviso diz o que fazer"


def test_versao_alvo_le_so_maior_e_menor(tmp_path, monkeypatch):
    (tmp_path / ".python-version").write_text("3.11.9\n", encoding="utf-8")
    monkeypatch.setattr(verificar, "RAIZ", str(tmp_path))

    assert verificar.versao_alvo() == "3.11"


def test_sem_o_arquivo_nao_ha_alvo(tmp_path, monkeypatch):
    monkeypatch.setattr(verificar, "RAIZ", str(tmp_path))

    assert verificar.versao_alvo() is None


def test_a_versao_do_interpretador_e_a_do_que_roda_os_testes():
    esperado = "%d.%d" % sys.version_info[:2]

    assert verificar.versao_do_interpretador(sys.executable) == esperado
    assert verificar.versao_do_interpretador("/nao/existe/python") is None


def test_o_script_do_venv_le_a_versao_do_arquivo_e_nao_a_repete():
    """Escrever "3.11" dentro do .ps1 criaria uma segunda verdade."""
    ps1 = _ler("scripts", "criar_venv.ps1")

    assert ".python-version" in ps1
    codigo = "\n".join(l for l in ps1.splitlines() if not l.lstrip().startswith("#"))
    assert not re.search(r"\b3\.1[0-9]\b", codigo.replace("$alvo", "")), \
        "o script tem uma versão escrita à mão"


def test_o_script_do_venv_so_apaga_o_proprio_venv_depois_de_achar_o_python():
    ps1 = _ler("scripts", "criar_venv.ps1")

    achou = ps1.index("if (-not $python)")
    apaga = ps1.index("Remove-Item")
    assert achou < apaga, "apagaria o .venv ANTES de saber se há o que pôr no lugar"
    assert '$venv -eq (Join-Path $raiz ".venv")' in ps1, "só apaga a pasta .venv da raiz"


def test_o_main_mostra_o_aviso_no_inicio_e_repete_no_fim(monkeypatch, capsys):
    """É o que se lê antes de commitar: o lembrete tem de estar no FIM, não só no começo."""
    monkeypatch.setattr(verificar, "interpretador", lambda: sys.executable)
    monkeypatch.setattr(verificar, "versao_alvo", lambda: "9.9")
    monkeypatch.setattr(verificar, "portao", lambda *a, **k: True)

    codigo = verificar.main(["--back"])

    saida = capsys.readouterr().out
    assert codigo == 0, "o aviso NÃO bloqueia"
    assert "aviso:" in saida and "Lembrete:" in saida
    assert saida.index("aviso:") < saida.index("Todos os") < saida.index("Lembrete:")


def test_versoes_iguais_nao_enchem_a_saida_de_aviso(monkeypatch, capsys):
    atual = "%d.%d" % sys.version_info[:2]
    monkeypatch.setattr(verificar, "interpretador", lambda: sys.executable)
    monkeypatch.setattr(verificar, "versao_alvo", lambda: atual)
    monkeypatch.setattr(verificar, "portao", lambda *a, **k: True)

    verificar.main(["--back"])

    saida = capsys.readouterr().out
    assert "aviso:" not in saida and "Lembrete:" not in saida
